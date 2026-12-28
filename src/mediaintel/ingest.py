"""Incremental ingestion for folders that keep growing.

- A manifest remembers (size, mtime, md5) per path, so unchanged files are never re-hashed.
- Files that look unfinished are held back: partial-download suffixes, zero bytes, or a modification time
  within the last few seconds (still copying). They are picked up on a later scan once settled.
- New content hashes go into a queue with attempts, last error and an exponential back-off; a hash already
  in the registry is recorded as another copy and never processed twice.
"""
from __future__ import annotations

import json
import mimetypes
import os
import time
from pathlib import Path

from .registry import Registry, md5_file, now

MEDIA_EXT = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".3gp", ".jpg", ".jpeg", ".png", ".webp", ".gif",
             ".mp3", ".wav", ".m4a"}
PARTIAL_SUFFIXES = (".part", ".crdownload", ".adding", ".tmp", ".download", ".partial")
MAX_ATTEMPTS = 3


def _load(p: Path, default):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def _save(p: Path, data) -> None:
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(tmp, p)


class Workspace:
    """registry.json, manifest.json, queue.json, store/, cache/ and index.sqlite under one folder."""

    def __init__(self, root: Path, settle_s: float = 10.0):
        self.settle_s = settle_s
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.reg = Registry(self.root / "registry.json")
        self.manifest_p = self.root / "manifest.json"
        self.queue_p = self.root / "queue.json"
        self.manifest = _load(self.manifest_p, {})
        self.queue = _load(self.queue_p, {})
        self.store = self.root / "store"
        self.cache = self.root / "cache"
        self.db = self.root / "index.sqlite"

    def save(self) -> None:
        self.reg.save()
        _save(self.manifest_p, self.manifest)
        _save(self.queue_p, self.queue)

    # ------------------------------------------------------------ scanning
    def scan(self, folders: list[Path]) -> dict:
        stats = {"seen": 0, "unchanged": 0, "hashed": 0, "new": 0, "duplicate": 0, "held_back": 0}
        for folder in folders:
            for p in sorted(Path(folder).rglob("*")):
                if not p.is_file():
                    continue
                name = p.name.lower()
                if name.endswith(PARTIAL_SUFFIXES):
                    stats["held_back"] += 1
                    self.manifest[str(p)] = {"state": "partial-name", "at": now()}
                    continue
                if p.suffix.lower() not in MEDIA_EXT:
                    continue
                stats["seen"] += 1
                st = p.stat()
                key = str(p)
                prev = self.manifest.get(key, {})
                if st.st_size == 0:
                    stats["held_back"] += 1
                    self.manifest[key] = {"state": "empty", "size": 0, "at": now()}
                    continue
                if prev.get("md5") and prev.get("size") == st.st_size and prev.get("mtime") == st.st_mtime:
                    stats["unchanged"] += 1
                    continue
                if time.time() - st.st_mtime < self.settle_s:
                    # modified moments ago: may still be copying or uploading; pick it up on a later scan
                    self.manifest[key] = {"state": "unstable", "size": st.st_size, "mtime": st.st_mtime, "at": now()}
                    stats["held_back"] += 1
                    continue
                h = md5_file(p)
                stats["hashed"] += 1
                self.manifest[key] = {"state": "ok", "size": st.st_size, "mtime": st.st_mtime, "md5": h, "at": now()}
                existed = h in self.reg.items
                mime = mimetypes.guess_type(p.name)[0] or ""
                self.reg.add_copy(h, {"kind": "local", "path": key, "name": p.name}, mime=mime, size=st.st_size)
                if existed:
                    stats["duplicate"] += 1
                else:
                    stats["new"] += 1
                if not self._complete(h) and h not in self.queue:
                    self.queue[h] = {"path": key, "attempts": 0, "next_try": 0, "last_error": None, "added": now()}
        self.save()
        return stats

    def _complete(self, h: str) -> bool:
        st = self.reg.items[h]["stages"]
        return st.get("summary", {}).get("status") == "done" and not any(
            v.get("status") == "failed" for v in st.values())

    # ------------------------------------------------------------ queue
    def due(self) -> list[str]:
        t = time.time()
        return [h for h, q in sorted(self.queue.items(), key=lambda kv: kv[1]["added"])
                if q["attempts"] < MAX_ATTEMPTS and q["next_try"] <= t]

    def record_result(self, h: str, report: dict) -> None:
        failed = {k: v for k, v in report.items() if isinstance(v, str) and v.startswith("failed")}
        q = self.queue.get(h)
        if q is None:
            return
        if failed:
            q["attempts"] += 1
            q["last_error"] = "; ".join(f"{k}: {v}" for k, v in failed.items())[:400]
            q["next_try"] = time.time() + 60 * (4 ** (q["attempts"] - 1))  # 1 min, 4 min, 16 min
            if q["attempts"] >= MAX_ATTEMPTS:
                q["gave_up"] = now()
        else:
            del self.queue[h]
        self.save()

    def find_source(self, h: str) -> Path | None:
        for c in self.reg.items[h]["copies"]:
            p = Path(c.get("path", ""))
            if c.get("path") and p.exists() and p.stat().st_size == (self.reg.items[h].get("bytes") or p.stat().st_size):
                return p
        return None
