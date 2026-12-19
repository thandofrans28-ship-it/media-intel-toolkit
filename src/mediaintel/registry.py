"""Content-addressed media registry.

One JSON file keyed by MD5 (the hash Google Drive already reports, so files can be
matched without downloading). Each entry records every known copy (Drive ids, local
paths, names) and the state of every processing stage. A stage is skipped when it is
already "done" with the same tool version and parameters, so nothing is processed twice.
"""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import os
import socket
import tempfile
import threading
import time
from pathlib import Path

STAGES = ["verify", "probe", "audio", "scenes", "keyframes", "contact", "ocr", "transcribe", "summary"]
VIDEO_ONLY = {"audio", "scenes", "keyframes", "contact", "ocr", "transcribe"}


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def md5_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(chunk), b""):
            h.update(b)
    return h.hexdigest()


def params_key(params: dict) -> str:
    return hashlib.sha1(json.dumps(params, sort_keys=True).encode()).hexdigest()[:12]


class Registry:
    _lock = threading.RLock()  # workers in one process share the registry; saves and stage writes take turns

    def __init__(self, path: Path):
        self.path = Path(path)
        self.data = {"schema": 1, "items": {}}
        if self.path.exists():
            self.data = json.loads(self.path.read_text(encoding="utf-8"))

    @property
    def items(self) -> dict:
        return self.data["items"]

    def save(self) -> None:
        # Atomic write so a killed run never leaves a half-written registry.
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".registry-")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=1, sort_keys=True)
                f.write("\n")
            for attempt in range(50):  # Windows refuses the swap while another process reads the file
                try:
                    os.replace(tmp, self.path)
                    break
                except PermissionError:
                    if attempt == 49:
                        raise
                    time.sleep(0.2)

    # ---- sources -------------------------------------------------------
    def add_copy(self, md5: str, copy: dict, mime: str = "", size: int | None = None) -> dict:
        it = self.items.setdefault(md5, {"md5": md5, "mime": mime, "bytes": size, "copies": [], "stages": {}})
        if mime and not it.get("mime"):
            it["mime"] = mime
        if size and not it.get("bytes"):
            it["bytes"] = size
        key = copy.get("drive_id") or copy.get("path")
        if not any((c.get("drive_id") or c.get("path")) == key for c in it["copies"]):
            it["copies"].append(copy)
        return it

    def import_drive_csv(self, csv_path: Path) -> int:
        """Load media_index_*.csv (md5,drive_id,name,mime,bytes,created_utc,duplicate_of)."""
        n = 0
        with open(csv_path, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                self.add_copy(
                    r["md5"],
                    {"kind": "drive", "drive_id": r["drive_id"], "name": r["name"],
                     "created_utc": r["created_utc"], "duplicate_of": r.get("duplicate_of") or None},
                    mime=r["mime"], size=int(r["bytes"]),
                )
                n += 1
        return n

    # ---- stage state ---------------------------------------------------
    def is_video(self, md5: str) -> bool:
        return self.items[md5].get("mime", "").startswith("video/")

    def stage_done(self, md5: str, stage: str, version: str, params: dict) -> bool:
        st = self.items[md5]["stages"].get(stage)
        if st and st.get("status") == "reused":  # outputs made elsewhere (e.g. on the laptop) count as done
            return True
        return bool(st and st.get("status") == "done" and st.get("version") == version
                    and st.get("params") == params_key(params))

    def set_stage(self, md5: str, stage: str, status: str, version: str = "", params: dict | None = None,
                  outputs: list[str] | None = None, metrics: dict | None = None, note: str = "") -> None:
        with self._lock:
            self._set_stage(md5, stage, status, version, params, outputs, metrics, note)

    def _set_stage(self, md5, stage, status, version, params, outputs, metrics, note) -> None:
        self.items[md5]["stages"][stage] = {
            "status": status, "version": version, "params": params_key(params or {}),
            "outputs": outputs or [], "metrics": metrics or {}, "note": note,
            "at": now(), "host": socket.gethostname(),
        }

    def plan(self) -> dict:
        """Per stage, which hashes still need work (not done or failed/blocked)."""
        out = {s: [] for s in STAGES}
        for md5, it in self.items.items():
            for s in STAGES:
                if s in VIDEO_ONLY and not it.get("mime", "").startswith("video/"):
                    continue
                st = it["stages"].get(s, {})
                if st.get("status") not in ("done", "reused"):
                    out[s].append(md5)
        return out
