"""mediaintel: privacy-first media intelligence for your own video library.

    mediaintel --ws WORKSPACE ingest FOLDER...   hash new files, skip unchanged ones, queue new content
    mediaintel --ws WORKSPACE run                 process the queue (retries with back-off), update the index
    mediaintel --ws WORKSPACE search WORDS...     timestamped search over speech, on-screen text and notes
    mediaintel --ws WORKSPACE serve               local search page on http://127.0.0.1:8765
    mediaintel --ws WORKSPACE status | quality | resources | reconcile DIR | export OUT
    mediaintel demo OUT                           make synthetic demo videos (no real media needed)
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from collections import Counter
from pathlib import Path

from . import intel as I
from . import stages as S
from .ingest import Workspace
from .pipeline import HAVE_ASR, HAVE_OCR, process


def _config(ws: Path) -> dict:
    f = ws / "config.json"
    return json.loads(f.read_text()) if f.exists() else {"projects": {}, "resources": None}


def _resources(cfg: dict, ws: Path) -> list[dict]:
    p = cfg.get("resources")
    if not p:
        return []
    p = Path(p) if Path(p).is_absolute() else ws / p
    return json.loads(p.read_text())["resources"] if p.exists() else []


def cmd_ingest(w: Workspace, a) -> None:
    st = w.scan([Path(f) for f in a.folders])
    print(json.dumps(st), f"| queue: {len(w.queue)}")


def cmd_run(w: Workspace, a) -> None:
    cfg = _config(w.root)
    res = _resources(cfg, w.root)
    resd = {r["id"]: r for r in res}
    opts = {"force": a.force, "ocr": not a.no_ocr, "transcribe": not a.no_transcribe}
    if a.model:
        opts["transcribe_params"] = {"model": a.model}
    done, tasks = [], []
    for h in w.due()[: a.limit or None]:
        src = w.find_source(h)
        if src is None:
            w.record_result(h, {"verify": "failed: source file missing or changed"})
            continue
        t = time.time()
        rep = process(w.reg, h, src, w.store, w.cache, opts)
        w.record_result(h, rep)
        done.append(h)
        print(h[:8], f"{time.time() - t:.1f}s", {k: v for k, v in rep.items() if k not in ("md5",)})
    if done:
        n = I.update_index(w.store, w.db, done)
        found = I.match_resources({h: w.reg.items[h] for h in done}, w.store, res) if res else {}
        for h in done:
            rel = I.classify(w.store, h, cfg.get("projects", {}))
            (w.store / h / "relevance.json").write_text(json.dumps(rel, indent=1))
            tasks += I.tasks_for(h, found, resd, rel)
        if tasks:
            tf = w.root / "tasks.csv"
            old = list(csv.DictReader(tf.open())) if tf.exists() else []
            seen = {(r["md5"], r["resource"]) for r in old}
            new = [t for t in tasks if (t["md5"], t["resource"]) not in seen]
            I.write_csv(old + [{k: (", ".join(v) if isinstance(v, list) else v) for k, v in t.items()} for t in new], tf)
            print(f"{len(new)} new suggested task(s) -> {tf}")
        print(f"index: +{n} rows for {len(done)} item(s)")
    left = [h for h, q in w.queue.items() if q.get("gave_up")]
    print(f"queue: {len(w.queue)} left, {len(left)} gave up after retries")


def cmd_search(w, a):
    for h, t, src, snip, _ in I.search(w.db, " ".join(a.words), a.limit):
        print(f"{h[:8]}  {(f'{t:.0f}s' if t is not None else '-'):>5}  {src:6}  {snip}")


def cmd_serve(w, a):
    from .serve import serve
    srv = serve(w.db, w.store, a.host, a.port)
    print(f"http://{a.host}:{a.port}  (Ctrl+C to stop)")
    srv.serve_forever()


def cmd_status(w, a):
    res = {r["id"]: r for r in _resources(_config(w.root), w.root)}
    found = I.match_resources(w.reg.items, w.store, list(res.values())) if res else {}
    by = {}
    for rid, ms in found.items():
        for m in ms:
            by.setdefault(m["md5"], set()).add(rid)
    c = Counter(I.ladder(it, w.store, by, res)["level"] for it in w.reg.items.values())
    print(json.dumps({"items": len(w.reg.items), "queue": len(w.queue), "levels": c}, indent=1))


def cmd_quality(w, a):
    rows = I.quality(w.reg.items, w.store) + [dict(r, issues=f"heard '{r['heard']}', likely '{r['suggested']}'")
                                              for r in I.name_suggestions(w.reg.items, w.store)]
    for r in rows:
        print(r["md5"][:8], r["issues"])
    print(f"{len(rows)} finding(s)")


def cmd_resources(w, a):
    res = _resources(_config(w.root), w.root)
    found = I.match_resources(w.reg.items, w.store, res)
    I.resource_report(res, found, w.root / "report")
    print(f"{len(res)} resources -> {w.root / 'report' / 'RESOURCES.md'}")


def cmd_reconcile(w, a):
    rows = I.reconcile(w.reg.items, w.store, [Path(d) for d in a.dirs])
    I.write_csv(rows, w.root / "reconcile.csv")
    print(dict(Counter(r["verdict"] for r in rows)), "->", w.root / "reconcile.csv")


def cmd_export(w, a):
    """Cards + transcripts as Markdown, plus a JSON index. Frames stay in the store."""
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    idx = []
    for h, it in w.reg.items.items():
        card = w.store / h / "card.md"
        if card.exists():
            (out / f"{h}.md").write_text(card.read_text(encoding="utf-8"), encoding="utf-8")
            idx.append({"md5": h, "names": [c.get("name") for c in it["copies"]], "mime": it.get("mime")})
    (out / "index.json").write_text(json.dumps(idx, indent=1))
    print(f"{len(idx)} card(s) -> {out}")


def cmd_demo(a):
    from .demo import make
    for p in make(Path(a.out)):
        print(p)


def cmd_doctor(a):
    import shutil
    print(json.dumps({"ffmpeg": bool(shutil.which("ffmpeg")), "ffprobe": bool(shutil.which("ffprobe")),
                      "transcription (faster-whisper)": HAVE_ASR, "ocr (rapidocr)": HAVE_OCR,
                      "memory_available_mb": S.mem_available_mb(),
                      "model_choice_for_base": S.choose_model("base", S.mem_available_mb())}, indent=1))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="mediaintel", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ws", default="mediaintel-workspace", help="workspace folder (registry, store, index)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("ingest"); s.add_argument("folders", nargs="+"); s.add_argument("--settle", type=float, default=10.0)
    s = sub.add_parser("run"); s.add_argument("--limit", type=int, default=0); s.add_argument("--force", action="store_true")
    s.add_argument("--no-ocr", action="store_true"); s.add_argument("--no-transcribe", action="store_true"); s.add_argument("--model")
    s = sub.add_parser("search"); s.add_argument("words", nargs="+"); s.add_argument("--limit", type=int, default=15)
    s = sub.add_parser("serve"); s.add_argument("--host", default="127.0.0.1"); s.add_argument("--port", type=int, default=8765)
    for n in ("status", "quality", "resources"):
        sub.add_parser(n)
    s = sub.add_parser("reconcile"); s.add_argument("dirs", nargs="+")
    s = sub.add_parser("export"); s.add_argument("out")
    s = sub.add_parser("demo"); s.add_argument("out")
    sub.add_parser("doctor")
    a = ap.parse_args(argv)
    if a.cmd == "demo":
        return cmd_demo(a)
    if a.cmd == "doctor":
        return cmd_doctor(a)
    w = Workspace(Path(a.ws), settle_s=getattr(a, "settle", 10.0))
    globals()["cmd_" + a.cmd](w, a)


if __name__ == "__main__":
    sys.exit(main())
