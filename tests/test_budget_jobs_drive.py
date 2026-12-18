import hashlib
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from mediaintel import budget as B  # noqa: E402
from mediaintel import jobs as J  # noqa: E402
from mediaintel.drive import ingest_drive  # noqa: E402
from mediaintel.ingest import Workspace  # noqa: E402

H = "d" * 32


def _video(store, h, words, ocr=None, dur=60.0, cuts=(10.0, 20.0, 30.0)):
    d = store / h
    d.mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps({"duration_s": dur, "width": 1080, "height": 1920}))
    (d / "transcript.json").write_text(json.dumps({"segments": [{"start": 0, "end": 5, "text": words}]}))
    (d / "scenes.json").write_text(json.dumps({"cuts_s": list(cuts)}))
    (d / "keyframes.json").write_text(json.dumps([{"t": t, "file": f"keyframes/k{i:02d}_{t:07.2f}.jpg"} for i, t in enumerate([0.5, 10.15, 20.15, 30.15])]))
    (d / "ocr.json").write_text(json.dumps(ocr or []))


def test_token_rules():
    assert B.image_tokens(384, 216) == 258 and B.image_tokens(1080, 1920) == 258 * 2 * 3
    assert B.text_tokens("abcd" * 10) == 10


def test_pack_skips_frames_when_text_carries_the_video(tmp_path):
    store = tmp_path / "s"
    _video(store, H, "word " * 200, ocr=[{"t": 0.5, "lines": [{"text": "Intro", "conf": 0.9}]},
                                          {"t": 10.15, "lines": [{"text": "Step one", "conf": 0.9}]},
                                          {"t": 20.15, "lines": [{"text": "Step two", "conf": 0.9}]},
                                          {"t": 30.15, "lines": [{"text": "Step two", "conf": 0.9}]}])
    p = B.pack(store, H, {"copies": [{"name": "x.mp4"}]})
    assert p["frames"] == [] and len(p["on_screen"]) == 3          # repeated line removed


def test_pack_adds_frames_for_silent_video_and_links(tmp_path):
    store = tmp_path / "s"
    _video(store, H, "hi", ocr=[{"t": 10.15, "lines": [{"text": "github.com/spotify/basic-pitch", "conf": 0.9}]}])
    p = B.pack(store, H, {"copies": []})
    whys = {f["why"] for f in p["frames"]}
    assert "speech is thin" in whys
    assert B.pack_tokens(p)["images"] > 0


def test_benchmark_counts_whole_video_once_per_upload_pass_and_model(tmp_path):
    store = tmp_path / "s"
    _video(store, H, "word " * 100, dur=100.0)
    items = {H: {"mime": "video/mp4", "copies": [{"kind": "drive"}, {"kind": "drive"}, {"kind": "local"}]}}
    s = B.benchmark(items, store, passes=5, models=2)["summary"]
    assert s["naive"]["calls"] == 2 * 5 * 2 and s["naive"]["tin"] == 26300 * 20
    assert s["whole_once"]["tin"] == 26300 and s["optimised"]["extract"]["calls"] == 1
    assert s["saving_vs_whole_once"]["input_tokens_pct"] > 90
    s2 = B.benchmark(items, store, already_analysed={H})["summary"]
    assert s2["optimised"]["extract"]["calls"] == 0                 # cached analysis is not repeated


def test_usage_log_and_summary(tmp_path):
    J.log_ai(tmp_path, "omniroute", "haiku", 1000, 200, 0.0002, "extract", H)
    J.log_ai(tmp_path, "omniroute", "haiku", 1000, 200, 0.0, "extract", H, cached=True)
    J.append_jsonl(tmp_path / "usage.jsonl", {"kind": "local", "wall_s": 3.5, "audio_s": 60, "frames_ocr": 8})
    u = J.usage_summary(tmp_path)
    assert u["ai_calls"] == 2 and u["by_model"]["omniroute/haiku"]["cached"] == 1
    assert u["audio_seconds_transcribed"] == 60 and u["frames_ocr"] == 8


def test_workers_follow_memory_and_cpu():
    assert J.suggested_workers(cpu=1, mem_mb=900) == 1
    assert J.suggested_workers(cpu=8, mem_mb=16000) == 4
    assert J.suggested_workers(cpu=4, mem_mb=700) == 1


def test_paused_runner_does_nothing(tmp_path):
    w = Workspace(tmp_path / "ws")
    w.queue[H] = {"path": "", "attempts": 0, "next_try": 0, "last_error": None, "added": "t"}
    r = J.Runner(w, workers=1)
    r.pause()
    assert r.run() == [] and H in w.queue
    r.resume()
    assert not r.paused


class _Drive(BaseHTTPRequestHandler):
    files = {}

    def log_message(self, *a):
        pass

    def do_GET(self):
        assert self.headers["Authorization"] == "Bearer tok"
        if self.path.startswith("/files?"):
            body = json.dumps({"files": [dict(id=k, **v["meta"]) for k, v in self.files.items()]}).encode()
        else:
            fid = self.path.split("/files/")[1].split("?")[0]
            body = self.files[fid]["data"]
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def test_drive_ingest_downloads_only_new_content(tmp_path):
    known, new = b"K" * 5000, b"N" * 3000
    mk = lambda b: hashlib.md5(b).hexdigest()  # noqa: E731
    _Drive.files = {
        "k1": {"meta": {"name": "old.mp4", "mimeType": "video/mp4", "size": "5000", "md5Checksum": mk(known)}, "data": known},
        "n1": {"meta": {"name": "new.mp4", "mimeType": "video/mp4", "size": "3000", "md5Checksum": mk(new)}, "data": new},
        "b1": {"meta": {"name": "bad.mp4", "mimeType": "video/mp4", "size": "10", "md5Checksum": "0" * 32}, "data": b"x" * 10},
        "d1": {"meta": {"name": "notes.gdoc", "mimeType": "application/vnd.google-apps.document"}, "data": b""},
    }
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Drive)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    w = Workspace(tmp_path / "ws")
    w.reg.add_copy(mk(known), {"kind": "local", "path": "/x/old.mp4"}, mime="video/mp4", size=5000)
    st = ingest_drive(w, "folder_1", "tok", api=f"http://127.0.0.1:{srv.server_address[1]}")
    srv.shutdown()
    assert st["known_no_download"] == 1 and st["bytes_saved"] == 5000
    assert st["downloaded"] == 1 and st["mismatch"] == 1 and st["skipped_type"] == 1
    assert mk(new) in w.queue and mk(known) not in w.queue
    assert not list((tmp_path / "ws" / "inbox").rglob("*.part"))
