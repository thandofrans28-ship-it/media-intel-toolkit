"""Queue runner for the app and the CLI: pause and resume, progress, history, usage and resource-aware workers.

- Pause: a PAUSED file in the workspace. The runner finishes the item it is on, then waits. Nothing is lost,
  because the registry is saved after every stage (that is the checkpoint).
- Progress: per item, which stages are done, read from the registry, so it survives restarts.
- history.jsonl: one line per processed item (time, md5, result per stage, seconds).
- usage.jsonl: one line per unit of work: local compute (audio seconds transcribed, frames OCR'd) and any
  model call an agent logs with `log_ai` (provider, model, tokens, USD). Local work costs nothing in money.
- Workers: transcription is memory-bound, so the worker count comes from free memory and CPU count.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

from . import intel as I
from . import stages as S
from .ingest import Workspace
from .pipeline import process
from .registry import STAGES, now

_REG_LOCK = threading.Lock()


def append_jsonl(p: Path, row: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    with _REG_LOCK, open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def read_jsonl(p: Path, limit: int | None = None) -> list[dict]:
    if not p.exists():
        return []
    rows = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
    return rows[-limit:] if limit else rows


def log_ai(ws: Path, provider: str, model: str, tokens_in: int, tokens_out: int, usd: float,
           purpose: str = "", md5: str | None = None, cached: bool = False) -> dict:
    """For agents and OmniRoute: record a model call against the library so usage can be compared."""
    row = {"at": now(), "kind": "ai", "provider": provider, "model": model, "tokens_in": int(tokens_in),
           "tokens_out": int(tokens_out), "usd": round(float(usd), 6), "purpose": purpose, "md5": md5,
           "cached": bool(cached)}
    append_jsonl(Path(ws) / "usage.jsonl", row)
    return row


def usage_summary(ws: Path) -> dict:
    rows = read_jsonl(Path(ws) / "usage.jsonl")
    ai = [r for r in rows if r["kind"] == "ai"]
    local = [r for r in rows if r["kind"] == "local"]
    by_model: dict = {}
    for r in ai:
        m = by_model.setdefault(f'{r["provider"]}/{r["model"]}', {"calls": 0, "tokens_in": 0, "tokens_out": 0, "usd": 0.0, "cached": 0})
        m["calls"] += 1
        m["tokens_in"] += r["tokens_in"]
        m["tokens_out"] += r["tokens_out"]
        m["usd"] = round(m["usd"] + r["usd"], 6)
        m["cached"] += r["cached"]
    return {"ai_calls": len(ai), "ai_usd": round(sum(r["usd"] for r in ai), 4), "by_model": by_model,
            "local_items": len(local), "local_seconds": round(sum(r.get("wall_s", 0) for r in local), 1),
            "audio_seconds_transcribed": round(sum(r.get("audio_s", 0) for r in local), 1),
            "frames_ocr": sum(r.get("frames_ocr", 0) for r in local)}


def suggested_workers(cpu: int | None = None, mem_mb: int | None = None, need_mb: int = 600) -> int:
    """One worker per free `need_mb` of memory (default: room for the base model), never more than half the
    CPUs, at least one. On a 1 GB sandbox this gives 1; on a 16 GB laptop with 8 cores, 4."""
    cpu = cpu or os.cpu_count() or 1
    mem_mb = mem_mb if mem_mb is not None else (S.mem_available_mb() or need_mb)
    return max(1, min(cpu // 2 or 1, mem_mb // need_mb))


def progress(w: Workspace, h: str) -> dict:
    st = w.reg.items[h]["stages"]
    want = [s for s in STAGES if s in st or s in ("verify", "probe", "summary")]
    done = [s for s in want if st.get(s, {}).get("status") in ("done", "reused")]
    failed = [s for s in want if st.get(s, {}).get("status") == "failed"]
    return {"done": len(done), "of": len(want), "failed": failed}


class Runner:
    def __init__(self, w: Workspace, opts: dict | None = None, workers: int | None = None):
        self.w = w
        self.opts = opts or {}
        self.workers = workers or suggested_workers()
        self.current: dict[str, float] = {}
        self.stop_flag = threading.Event()

    # ---- pause / resume ---------------------------------------------------
    @property
    def paused(self) -> bool:
        return (self.w.root / "PAUSED").exists()

    def pause(self) -> None:
        (self.w.root / "PAUSED").write_text(now(), encoding="utf-8")

    def resume(self) -> None:
        (self.w.root / "PAUSED").unlink(missing_ok=True)

    # ---- one item -----------------------------------------------------------
    def _one(self, h: str) -> dict:
        src = self.w.find_source(h)
        if src is None:
            rep = {"md5": h, "verify": "failed: source file missing or changed"}
        else:
            self.current[h] = time.time()
            t = time.time()
            rep = process(self.w.reg, h, src, self.w.store, self.w.cache, self.opts)
            rep["wall_s"] = round(time.time() - t, 2)
            self.current.pop(h, None)
            meta = self.w.store / h / "meta.json"
            dur = json.loads(meta.read_text(encoding="utf-8")).get("duration_s", 0) if meta.exists() else 0
            ocr = self.w.store / h / "ocr.json"
            append_jsonl(self.w.root / "usage.jsonl", {
                "at": now(), "kind": "local", "md5": h, "wall_s": rep["wall_s"],
                "audio_s": dur if rep.get("transcribe") == "done" else 0,
                "frames_ocr": len(json.loads(ocr.read_text(encoding="utf-8"))) if rep.get("ocr") == "done" and ocr.exists() else 0,
                "usd": 0.0})
        with _REG_LOCK:
            self.w.record_result(h, rep)
        append_jsonl(self.w.root / "history.jsonl", {"at": now(), **rep})
        return rep

    def run(self, limit: int = 0) -> list[dict]:
        """Process due items until the queue is empty, paused or `limit` reached. Returns reports."""
        reports: list[dict] = []
        while not self.stop_flag.is_set():
            if self.paused:
                break
            due = [h for h in self.w.due() if h not in self.current]
            if limit:
                due = due[: max(0, limit - len(reports))]
            if not due:
                break
            batch = due[: self.workers]
            if self.workers == 1 or len(batch) == 1:
                reports += [self._one(h) for h in batch]
            else:
                out: list[dict] = []
                ts = [threading.Thread(target=lambda h=h: out.append(self._one(h))) for h in batch]
                for t in ts:
                    t.start()
                for t in ts:
                    t.join()
                reports += out
            I.update_index(self.w.store, self.w.db, [r["md5"] for r in reports[-len(batch):]])
            if limit and len(reports) >= limit:
                break
        return reports
