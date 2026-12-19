import json
import os
import shutil
import sys
import time
import urllib.request
from pathlib import Path
from threading import Thread

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from mediaintel import intel as I  # noqa: E402
from mediaintel import stages as S  # noqa: E402
from mediaintel.ingest import MAX_ATTEMPTS, Workspace  # noqa: E402


def _old(p: Path) -> None:
    t = time.time() - 3600
    os.utime(p, (t, t))


def test_scan_is_incremental_and_dedupes(tmp_path):
    src = tmp_path / "in"
    src.mkdir()
    (src / "a.mp4").write_bytes(b"A" * 1000)
    (src / "b.mp4").write_bytes(b"A" * 1000)          # same content, different name
    (src / "c.mp4.part").write_bytes(b"C" * 10)        # unfinished download
    (src / "d.mp4").write_bytes(b"")                   # empty upload
    for p in src.iterdir():
        _old(p)
    w = Workspace(tmp_path / "ws", settle_s=5)
    st = w.scan([src])
    assert st["hashed"] == 2 and st["new"] == 1 and st["duplicate"] == 1 and st["held_back"] == 2
    assert len(w.queue) == 1                            # one content hash, queued once
    st2 = Workspace(tmp_path / "ws", settle_s=5).scan([src])
    assert st2["unchanged"] == 2 and st2["hashed"] == 0  # nothing re-hashed on the next scan


def test_recently_modified_file_is_held_until_settled(tmp_path):
    src = tmp_path / "in"
    src.mkdir()
    f = src / "new.mp4"
    f.write_bytes(b"N" * 500)                           # mtime = now: still copying?
    w = Workspace(tmp_path / "ws", settle_s=30)
    assert w.scan([src])["held_back"] == 1 and not w.queue
    _old(f)
    assert w.scan([src])["new"] == 1 and len(w.queue) == 1


def test_failed_items_back_off_and_give_up(tmp_path):
    src = tmp_path / "in"
    src.mkdir()
    (src / "x.mp4").write_bytes(b"X" * 100)
    _old(src / "x.mp4")
    w = Workspace(tmp_path / "ws", settle_s=1)
    w.scan([src])
    h = next(iter(w.queue))
    for i in range(MAX_ATTEMPTS):
        w.queue[h]["next_try"] = 0
        assert w.due() == [h]
        w.record_result(h, {"md5": h, "probe": "failed: bad file"})
        assert w.queue[h]["attempts"] == i + 1 and w.queue[h]["next_try"] > time.time()
    w.queue[h]["next_try"] = 0
    assert w.due() == [] and w.queue[h]["gave_up"]
    w2 = Workspace(tmp_path / "ws")
    assert w2.queue[h]["attempts"] == MAX_ATTEMPTS     # queue survives restarts


def test_model_choice_follows_measured_memory():
    assert S.choose_model("base", 2000)[0] == "base"
    assert S.choose_model("base", 376)[0] == "tiny"     # base was killed at 421 MB with ~376 MB free
    assert S.choose_model("base", 250)[0] is None
    assert S.choose_model("tiny", 5000)[0] == "tiny"    # never above what was asked for


def _fake_item(store: Path, h: str, text: str):
    (store / h).mkdir(parents=True)
    (store / h / "transcript.json").write_text(json.dumps({"segments": [{"start": 1.0, "end": 2.0, "text": text}]}))


def test_incremental_index_replaces_only_given_items(tmp_path):
    store, db = tmp_path / "store", tmp_path / "i.sqlite"
    _fake_item(store, "a" * 32, "solar inverter sizing")
    _fake_item(store, "b" * 32, "scroll hero video")
    I.update_index(store, db, ["a" * 32, "b" * 32])
    (store / ("a" * 32) / "transcript.json").write_text(json.dumps({"segments": [{"start": 3.0, "end": 4.0, "text": "battery storage"}]}))
    I.update_index(store, db, ["a" * 32])
    assert I.search(db, "inverter") == []
    assert I.search(db, "battery")[0][0] == "a" * 32 and I.search(db, "hero")[0][0] == "b" * 32


def test_relevance_and_tasks(tmp_path):
    store = tmp_path / "store"
    _fake_item(store, "a" * 32, "We render it with HyperFrames and a solar panel")
    rel = I.classify(store, "a" * 32, {"Explainers": ["hyperframes", "remotion"], "EE": ["solar", "inverter"], "Games": ["roblox"]})
    assert [r["project"] for r in rel] == ["Explainers", "EE"] or [r["project"] for r in rel] == ["EE", "Explainers"]
    res = {"hf": {"name": "HyperFrames", "projects": ["Explainers"], "next_action": "render a pilot", "verification": {"status": "verified"}},
           "bad": {"name": "Bypass", "projects": [], "next_action": "no", "verification": {"status": "rejected"}}}
    found = {"hf": [{"md5": "a" * 32, "t": 1.0}], "bad": [{"md5": "a" * 32, "t": 1.0}]}
    tasks = I.tasks_for("a" * 32, found, res, rel)
    assert [t["resource"] for t in tasks] == ["HyperFrames"]   # rejected resources never become tasks


def test_local_server_is_loopback_and_escapes(tmp_path):
    from mediaintel.serve import serve
    store, db = tmp_path / "store", tmp_path / "i.sqlite"
    _fake_item(store, "a" * 32, "<script>alert(1)</script> inverter")
    I.update_index(store, db, ["a" * 32])
    srv = serve(db, store, port=0)
    assert srv.server_address[0] == "127.0.0.1"
    Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    page = urllib.request.urlopen(f"http://127.0.0.1:{port}/?q=inverter").read().decode()
    assert "<script>alert" not in page and "inverter" in page
    api = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/search?q=inverter").read())
    assert api[0]["md5"] == "a" * 32
    with pytest.raises(urllib.error.HTTPError):
        urllib.request.urlopen(f"http://127.0.0.1:{port}/card/../../etc/passwd")
    srv.shutdown()


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_end_to_end_on_synthetic_media(tmp_path):
    from mediaintel.cli import main
    from mediaintel.demo import make
    made = make(tmp_path / "demo")
    for p in made:
        _old(p)
    main(["--ws", str(tmp_path / "ws"), "ingest", str(tmp_path / "demo"), "--settle", "0"])
    main(["--ws", str(tmp_path / "ws"), "run", "--no-transcribe"])
    w = Workspace(tmp_path / "ws")
    assert len(w.reg.items) == 2 and not w.queue                 # duplicate copy processed once
    for it in w.reg.items.values():
        st = it["stages"]
        assert st["keyframes"]["status"] == "done" and st["summary"]["status"] == "done"
        assert len(it["copies"]) in (1, 2)
    if any((w.store / h / "ocr.json").exists() for h in w.reg.items):
        assert I.search(w.db, "inverter")                        # on-screen text is searchable
