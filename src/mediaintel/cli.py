"""mediaintel: privacy-first media intelligence for your own video library.

    mediaintel --ws WORKSPACE ingest FOLDER...   hash new files, skip unchanged ones, queue new content
    mediaintel --ws WORKSPACE run                 process the queue (retries with back-off), update the index
    mediaintel --ws WORKSPACE search WORDS...     timestamped search over speech, on-screen text and notes
    mediaintel --ws WORKSPACE app                 the app: library, upload, queue, ask, usage (http://127.0.0.1:8765)
    mediaintel --ws WORKSPACE ask QUESTION...     source-linked passages, grouped by video, no model needed
    mediaintel --ws WORKSPACE drive FOLDER_ID     ingest a Drive folder; known hashes are never downloaded
    mediaintel --ws WORKSPACE pause | resume      pause or resume the queue (also from the app)
    mediaintel --ws WORKSPACE budget              AI-usage benchmark: whole video vs compact packs
    mediaintel --ws WORKSPACE pack MD5            the compact hand-off an agent gets instead of the video
    mediaintel --ws WORKSPACE usage | log-ai ...  model calls and local work, for cost tracking
    mediaintel --ws WORKSPACE status | quality | resources | reconcile DIR | export OUT
    mediaintel qc DIR [--json] [--max-cps N]      batch audio WAV & subtitle SRT quality control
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
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"projects": {}, "resources": None}


def _resources(cfg: dict, ws: Path) -> list[dict]:
    p = cfg.get("resources")
    if not p:
        return []
    p = Path(p) if Path(p).is_absolute() else ws / p
    return json.loads(p.read_text(encoding="utf-8"))["resources"] if p.exists() else []


def cmd_ingest(w: Workspace, a) -> None:
    st = w.scan([Path(f) for f in a.folders])
    print(json.dumps(st), f"| queue: {len(w.queue)}")


def cmd_run(w: Workspace, a) -> None:
    from .jobs import Runner, suggested_workers
    cfg = _config(w.root)
    res = _resources(cfg, w.root)
    resd = {r["id"]: r for r in res}
    opts = {"force": a.force, "ocr": not a.no_ocr, "transcribe": not a.no_transcribe}
    if a.model:
        opts["transcribe_params"] = {"model": a.model}
    r = Runner(w, opts, a.workers or suggested_workers())
    if r.paused:
        print("queue is paused; run `mediaintel resume` first")
        return
    reports = r.run(a.limit)
    done = [x["md5"] for x in reports]
    for x in reports:
        print(x["md5"][:8], f'{x.get("wall_s", 0):.1f}s', {k: v for k, v in x.items() if k not in ("md5", "wall_s")})
    tasks = []
    if done:
        found = I.match_resources({h: w.reg.items[h] for h in done}, w.store, res) if res else {}
        for h in done:
            rel = I.classify(w.store, h, cfg.get("projects", {}))
            (w.store / h).mkdir(parents=True, exist_ok=True)
            (w.store / h / "relevance.json").write_text(json.dumps(rel, indent=1), encoding="utf-8")
            tasks += I.tasks_for(h, found, resd, rel)
        if tasks:
            tf = w.root / "tasks.csv"
            old = list(csv.DictReader(tf.open())) if tf.exists() else []
            seen = {(r_["md5"], r_["resource"]) for r_ in old}
            new = [t for t in tasks if (t["md5"], t["resource"]) not in seen]
            I.write_csv(old + [{k: (", ".join(v) if isinstance(v, list) else v) for k, v in t.items()} for t in new], tf)
            print(f"{len(new)} new suggested task(s) -> {tf}")
        print(f"index updated for {len(done)} item(s), {r.workers} worker(s)")
    left = [h for h, q in w.queue.items() if q.get("gave_up")]
    print(f"queue: {len(w.queue)} left, {len(left)} gave up after retries")


def cmd_app(w, a):
    from .serve import serve
    srv, app = serve(w.root, a.host, a.port, workers=a.workers)
    print(f"http://{a.host}:{a.port}  (Ctrl+C to stop)\nsession token for scripts: {app.token}")
    if a.host not in ("127.0.0.1", "localhost"):
        print("warning: listening beyond this computer; anyone who can reach it can read your library's text")
    srv.serve_forever()


cmd_serve = cmd_app


def cmd_ask(w, a):
    for g in I.ask(w.db, w.store, " ".join(a.words)):
        name = next((c.get("name") for c in w.reg.items.get(g["md5"], {}).get("copies", []) if c.get("name")), g["md5"][:8])
        print(f"== {name}  ({g['md5'][:8]}, score {g['score']})")
        for p in g["passages"]:
            t = f"{p['t']:.0f}s" if p["t"] is not None else "note"
            print(f"   {t:>6} {p['source']:6} {p['text']}")


def cmd_drive(w, a):
    import os
    from .drive import ingest_drive
    tok = os.environ.get("MI_DRIVE_TOKEN")
    if not tok:
        print("set MI_DRIVE_TOKEN to an OAuth access token with drive.readonly (e.g. from gcloud auth print-access-token)")
        return
    print(json.dumps(ingest_drive(w, a.folder_id, tok, max_mb=a.max_mb, dry_run=a.dry_run), indent=1))


def cmd_pause(w, a):
    from .jobs import Runner
    Runner(w).pause()
    print("paused: the current item finishes, then the queue waits")


def cmd_resume(w, a):
    from .jobs import Runner
    Runner(w).resume()
    print("resumed")


def cmd_budget(w, a):
    from . import budget as B
    res = B.benchmark(w.reg.items, w.store, passes=a.passes, models=a.models, verify_share=a.verify_share)
    out = Path(a.out) if a.out else w.root / "budget.json"
    out.write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(json.dumps(res["summary"], indent=1))
    print(f"per-video rows -> {out}")


def cmd_pack(w, a):
    from . import budget as B
    h = next((x for x in w.reg.items if x.startswith(a.md5)), None)
    if not h:
        print("no such item")
        return
    p = B.pack(w.store, h, w.reg.items[h])
    print(json.dumps({**p, "tokens": B.pack_tokens(p)}, indent=1, ensure_ascii=False))


def cmd_usage(w, a):
    from .jobs import usage_summary
    print(json.dumps(usage_summary(w.root), indent=1))


def cmd_log_ai(w, a):
    from .jobs import log_ai
    print(json.dumps(log_ai(w.root, a.provider, a.model, a.tokens_in, a.tokens_out, a.usd, a.purpose, a.md5, a.cached)))


def cmd_search(w, a):
    for h, t, src, snip, _ in I.search(w.db, " ".join(a.words), a.limit):
        print(f"{h[:8]}  {(f'{t:.0f}s' if t is not None else '-'):>5}  {src:6}  {snip}")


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
    (out / "index.json").write_text(json.dumps(idx, indent=1), encoding="utf-8")
    print(f"{len(idx)} card(s) -> {out}")


def cmd_demo(a):
    from .demo import make
    for p in make(Path(a.out)):
        print(p)


def cmd_chapters(w, a):
    from mediaintel.chapters import segment_chapters_from_cues, format_youtube_chapters, format_chapters_export
    from mediaintel.subtitles import parse_srt
    h = next((x for x in w.reg.items if x.startswith(a.md5)), None)
    if not h:
        print("no such item")
        return
    sub_path = w.store / h / "subtitles.srt"
    if not sub_path.exists():
        print("no subtitles.srt found for item; run `mediaintel run` first")
        return
    cues = parse_srt(sub_path.read_text(encoding="utf-8", errors="replace"))
    chapters = segment_chapters_from_cues(cues, min_gap_s=a.min_gap)
    if a.format:
        out_str = format_chapters_export(chapters, fmt=a.format, title=a.title, fps=a.fps)
    else:
        out_str = format_youtube_chapters(chapters)
    if a.out:
        Path(a.out).write_text(out_str, encoding="utf-8")
        print(f"chapters exported -> {a.out}")
    else:
        print(out_str, end="")


def cmd_qc(a):
    from .batch_qc import run_batch_qc
    rep = run_batch_qc(Path(a.directory), max_cps_limit=a.max_cps)
    if a.json:
        print(json.dumps(rep, indent=2))
    else:
        status = "PASS" if rep["all_passed"] else "FAIL"
        print(f"QC {status}: {rep['wav_count']} WAV, {rep['srt_count']} SRT in {rep['directory']}")
        for w in rep["wav_reports"]:
            print(f"  [WAV {'OK' if w['passed'] else 'FAIL'}] {w['file']} peak={w['peak_dbfs']:.2f}dBFS clips={w['clipped_samples']}")
        for s in rep["srt_reports"]:
            print(f"  [SRT {'OK' if s['passed'] else 'FAIL'}] {s['file']} cues={s['cue_count']} max_cps={s['max_cps']:.1f} overlaps={s['overlaps']}")
    return 0 if rep["all_passed"] else 1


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
    s.add_argument("--workers", type=int, default=0, help="default: from free memory and CPU count")
    s.add_argument("--no-ocr", action="store_true"); s.add_argument("--no-transcribe", action="store_true"); s.add_argument("--model")
    s = sub.add_parser("search"); s.add_argument("words", nargs="+"); s.add_argument("--limit", type=int, default=15)
    for n in ("serve", "app"):
        s = sub.add_parser(n); s.add_argument("--host", default="127.0.0.1"); s.add_argument("--port", type=int, default=8765)
        s.add_argument("--workers", type=int, default=0)
    s = sub.add_parser("ask"); s.add_argument("words", nargs="+")
    s = sub.add_parser("drive"); s.add_argument("folder_id"); s.add_argument("--max-mb", type=int, default=2048)
    s.add_argument("--dry-run", action="store_true")
    for n in ("pause", "resume", "usage"):
        sub.add_parser(n)
    s = sub.add_parser("budget"); s.add_argument("--passes", type=int, default=5); s.add_argument("--models", type=int, default=2)
    s.add_argument("--verify-share", type=float, default=0.1); s.add_argument("--out")
    s = sub.add_parser("pack"); s.add_argument("md5")
    s = sub.add_parser("log-ai"); s.add_argument("--provider", required=True); s.add_argument("--model", required=True)
    s.add_argument("--tokens-in", type=int, required=True); s.add_argument("--tokens-out", type=int, default=0)
    s.add_argument("--usd", type=float, default=0.0); s.add_argument("--purpose", default=""); s.add_argument("--md5")
    s.add_argument("--cached", action="store_true")
    for n in ("status", "quality", "resources"):
        sub.add_parser(n)
    s = sub.add_parser("reconcile"); s.add_argument("dirs", nargs="+")
    s = sub.add_parser("export"); s.add_argument("out")
    s = sub.add_parser("demo"); s.add_argument("out")
    s = sub.add_parser("qc"); s.add_argument("directory"); s.add_argument("--json", action="store_true")
    s.add_argument("--max-cps", type=float, default=22.0)
    s = sub.add_parser("chapters"); s.add_argument("md5"); s.add_argument("--format", choices=["audacity", "edl"])
    s.add_argument("--min-gap", type=float, default=2.0); s.add_argument("--title", default="MEDIAINTEL_TIMELINE")
    s.add_argument("--fps", type=int, default=25); s.add_argument("--out")
    sub.add_parser("doctor")
    a = ap.parse_args(argv)
    if a.cmd == "demo":
        return cmd_demo(a)
    if a.cmd == "qc":
        return cmd_qc(a)
    if a.cmd == "doctor":
        return cmd_doctor(a)
    w = Workspace(Path(a.ws), settle_s=getattr(a, "settle", 10.0))
    globals()["cmd_" + a.cmd.replace("-", "_")](w, a)


if __name__ == "__main__":
    sys.exit(main())
