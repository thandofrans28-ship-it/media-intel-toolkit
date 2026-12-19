import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from mediaintel.stages import pick_times
from mediaintel.registry import Registry


def test_pick_times_caps_and_fills():
    t = pick_times(60, [], 1.5, 5.0, 24)
    assert t[0] == 0.5 and len(t) >= 11 and all(b > a for a, b in zip(t, t[1:]))
    assert len(pick_times(600, [i * 0.5 for i in range(1, 1000)], 1.5, 5.0, 24)) == 24


def test_pick_times_ignores_cuts_too_close():
    t = pick_times(10, [0.6, 0.7, 4.0], 1.5, 5.0, 24)
    assert 0.75 not in t and 4.15 in t


def test_stage_skip_depends_on_version_and_params(tmp_path):
    r = Registry(tmp_path / "r.json")
    r.add_copy("a" * 32, {"kind": "drive", "drive_id": "x", "name": "n.mp4"}, mime="video/mp4", size=1)
    r.set_stage("a" * 32, "scenes", "done", "1", {"threshold": 0.3})
    assert r.stage_done("a" * 32, "scenes", "1", {"threshold": 0.3})
    assert not r.stage_done("a" * 32, "scenes", "2", {"threshold": 0.3})
    assert not r.stage_done("a" * 32, "scenes", "1", {"threshold": 0.4})
    r.save()
    assert Registry(tmp_path / "r.json").plan()["scenes"] == []


def test_duplicate_copies_collapse(tmp_path):
    r = Registry(tmp_path / "r.json")
    for i in range(3):
        r.add_copy("b" * 32, {"kind": "drive", "drive_id": f"id{i}", "name": "same.mp4"}, mime="video/mp4")
    r.add_copy("b" * 32, {"kind": "drive", "drive_id": "id0", "name": "same.mp4"})
    assert len(r.items) == 1 and len(r.items["b" * 32]["copies"]) == 3


def test_reused_counts_as_done(tmp_path):
    r = Registry(tmp_path / "r.json")
    r.add_copy("c" * 32, {"kind": "local", "path": "/x.mp4"}, mime="video/mp4")
    r.items["c" * 32]["stages"]["transcribe"] = {"status": "reused", "outputs": ["laptop:x.srt"]}
    assert r.stage_done("c" * 32, "transcribe", "9", {"any": 1})


def test_pick_times_keeps_every_shot_before_fillers():
    # 20 shots in 120 s with long shots in between: v2 thinned evenly and dropped shots; v3 keeps them all
    cuts = [i * 6.0 for i in range(1, 20)]
    t = pick_times(120, cuts, 1.5, 5.0, 24)
    assert len(t) <= 24
    for c in cuts:
        assert any(c <= x < c + 6.0 for x in t), c
