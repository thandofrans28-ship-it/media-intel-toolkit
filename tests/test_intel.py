import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from mediaintel import intel as I  # noqa: E402

A = "a" * 32
B = "b" * 32
TEXT_A = "today we build a game with lua and love two d and open source pixel art from the community"
TEXT_B = "five settings make your assistant smarter connect apps memory custom instructions and schedules"


def _store(tmp: Path) -> tuple[dict, Path]:
    store = tmp / "store"
    for h, txt, pid in [(A, TEXT_A, "tiktok:v12025gd0000c928bibc77u6d991mb8g"), (B, TEXT_B, None)]:
        d = store / h
        d.mkdir(parents=True)
        segs = [{"start": i * 5.0, "end": i * 5.0 + 4, "text": w} for i, w in enumerate(txt.split(" and "))]
        (d / "transcript.json").write_text(json.dumps({"model": "base", "language": "en", "segments": segs}))
        (d / "meta.json").write_text(json.dumps({"duration_s": 30, "platform_id": pid}))
    (store / A / "ocr.json").write_text(json.dumps([{"t": 1.0, "lines": [{"text": "LOVE2D github.com/x/legend", "conf": 0.9}]}]))
    items = {A: {"md5": A, "mime": "video/mp4", "stages": {}, "copies": [{"name": "1c49ec4286e6f2a7.mp4"}]},
             B: {"md5": B, "mime": "video/mp4", "stages": {}, "copies": [{"name": "zz.mp4"}]}}
    return items, store


def test_search_index_finds_speech_and_ocr(tmp_path):
    items, store = _store(tmp_path)
    db = tmp_path / "s.sqlite"
    n = I.build_index(items, store, db)
    assert n["speech"] > 0 and n["ocr"] == 1
    hits = I.search(db, "love2d")
    assert hits and hits[0][0] == A and hits[0][2] == "ocr"
    assert I.search(db, "custom instructions")[0][0] == B


def test_resource_aliases_match_mishearings(tmp_path):
    items, store = _store(tmp_path)
    res = [{"id": "love", "name": "LÖVE", "kind": "framework", "aliases": ["love two d", "love2d"]}]
    found = I.match_resources(items, store, res)
    srcs = {m["source"] for m in found["love"]}
    assert srcs == {"speech", "ocr"}


def test_quality_flags_drift_and_loops(tmp_path):
    items, store = _store(tmp_path)
    segs = [{"start": 0, "end": 2, "text": "hello there everyone welcome"},
            {"start": 2, "end": 4, "text": "Ειδιώσσετε καλύτερη είναι θερδο καλήτευση"},
            {"start": 4, "end": 6, "text": "same line"}, {"start": 6, "end": 8, "text": "same line"},
            {"start": 8, "end": 10, "text": "Same line"}]
    (store / A / "transcript.json").write_text(json.dumps({"model": "tiny", "language": "en", "segments": segs}))
    rows = I.quality(items, store)
    assert len(rows) == 1 and "script drift" in rows[0]["issues"] and "repeated line" in rows[0]["issues"]


def test_reconcile_prefers_hash_then_id_then_text(tmp_path):
    items, store = _store(tmp_path)
    prior = tmp_path / "prior"
    prior.mkdir()
    (prior / f"{A}.txt").write_text(TEXT_A)                       # md5 in name, text agrees
    (prior / "clip_v12025gd0000c928bibc77u6d991mb8g.srt").write_text(
        "1\n00:00:00,000 --> 00:00:04,000\n" + TEXT_A + "\n")      # platform id
    (prior / "random_name.json").write_text(json.dumps({"segments": [{"text": TEXT_B}]}))  # text only
    (prior / f"{B}_wrong.txt").write_text(TEXT_A)                 # mislabelled: name says B, text is A
    rows = {Path(r["file"]).name: r for r in I.reconcile(items, store, [prior])}
    assert rows[f"{A}.txt"]["verdict"] == "confirmed by text"
    assert rows["clip_v12025gd0000c928bibc77u6d991mb8g.srt"]["method"] == "platform id"
    assert rows["random_name.json"]["md5"] == B and rows["random_name.json"]["method"] == "transcript text"
    assert rows[f"{B}_wrong.txt"]["verdict"] == "name only"


def test_ladder_requires_every_lower_rung():
    it = {"md5": A, "mime": "video/mp4", "stages": {"probe": {"status": "done"}, "transcribe": {"status": "done"}}}
    L = I.ladder(it, Path("/nonexistent"), {}, {})
    assert L["Transcribed"] and not L["Frames extracted"] and L["level"] == "Indexed"
