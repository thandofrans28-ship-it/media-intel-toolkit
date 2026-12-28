"""The app's HTTP surface: loopback only, Host check, token on every change, upload dedupe, tags, export."""
import http.client
import io
import json
import sys
import zipfile
from pathlib import Path
from threading import Thread

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from mediaintel import intel as I  # noqa: E402
from mediaintel.serve import serve  # noqa: E402

H = "c" * 32


@pytest.fixture()
def app(tmp_path):
    ws = tmp_path / "ws"
    srv, app = serve(ws, port=0, workers=1, token="t0k")
    # one processed item with a hostile transcript, a keyframe and notes
    d = app.w.store / H
    (d / "keyframes").mkdir(parents=True)
    (d / "keyframes" / "k00_0000.50.jpg").write_bytes(b"\xff\xd8jpg")
    (d / "keyframes.json").write_text(json.dumps([{"t": 0.5, "file": "keyframes/k00_0000.50.jpg"}]))
    (d / "meta.json").write_text(json.dumps({"duration_s": 20, "width": 576, "height": 1024}))
    (d / "transcript.json").write_text(json.dumps({"segments": [{"start": 3.0, "end": 5.0, "text": "<script>x</script> hum a melody into midi"}]}))
    (d / "notes.json").write_text(json.dumps({"notes": ["Basic Pitch turns audio into MIDI"]}))
    (d / "card.md").write_text("# Media card\n")
    app.w.reg.add_copy(H, {"kind": "drive", "name": "melody.mp4"}, mime="video/mp4", size=10)
    app.w.save()
    I.update_index(app.w.store, app.w.db, [H])
    Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1], app
    srv.shutdown()


def req(port, method, path, body=None, headers=None, host=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    h = {"Host": host or f"127.0.0.1:{port}", **(headers or {})}
    c.request(method, path, body=body, headers=h)
    r = c.getresponse()
    data = r.read()
    return r.status, data


def test_binds_loopback_and_rejects_foreign_host(app, tmp_path):
    port, a = app
    assert req(port, "GET", "/api/state")[0] == 200
    assert req(port, "GET", "/api/state", host="evil.example:80")[0] == 403  # DNS rebinding
    srv, _ = serve(tmp_path / "ws2", port=0)
    assert srv.server_address[0] == "127.0.0.1"
    srv.server_close()


def test_changes_need_the_token(app):
    port, a = app
    assert req(port, "POST", "/api/pause")[0] == 403
    assert req(port, "POST", "/api/pause", headers={"X-MI-Token": "wrong"})[0] == 403
    assert req(port, "POST", "/api/pause", headers={"X-MI-Token": "t0k"})[0] == 200
    assert a.runner.paused
    assert req(port, "POST", "/api/resume", headers={"X-MI-Token": "t0k"})[0] == 200
    assert not a.runner.paused


def test_page_carries_token_and_strict_headers(app):
    port, _ = app
    c = http.client.HTTPConnection("127.0.0.1", port)
    c.request("GET", "/", headers={"Host": f"127.0.0.1:{port}"})
    r = c.getresponse()
    page = r.read().decode()
    assert 'content="t0k"' in page and "frame-ancestors 'none'" in r.getheader("Content-Security-Policy")


def test_upload_dedupes_by_content_and_rejects_bad_types(app):
    port, a = app
    t = {"X-MI-Token": "t0k"}
    s1, b1 = req(port, "POST", "/api/upload?name=clip.mp4", b"V" * 2000, t)
    s2, b2 = req(port, "POST", "/api/upload?name=../../copy.mp4", b"V" * 2000, t)
    assert s1 == 200 and json.loads(b1)["new"] == 1
    assert s2 == 200 and json.loads(b2)["duplicate"] == 1           # same bytes: no second job
    assert all(p.parent.name == "uploads" for p in (a.w.root / "inbox").rglob("*.mp4"))  # no path escape
    assert req(port, "POST", "/api/upload?name=run.sh", b"#!/bin/sh", t)[0] == 400


def test_search_and_ask_return_json_with_timestamps(app):
    port, _ = app
    s, b = req(port, "GET", "/api/ask?q=midi")
    res = json.loads(b)
    assert s == 200 and res[0]["md5"] == H and res[0]["title"] == "melody.mp4"
    assert any(p["t"] == 3.0 for p in res[0]["passages"])
    assert any(p["source"] == "notes" for p in res[0]["passages"])  # notes are indexed incrementally too


def test_media_paths_are_whitelisted(app):
    port, _ = app
    assert req(port, "GET", f"/media/{H}/keyframes/k00_0000.50.jpg")[0] == 200
    assert req(port, "GET", f"/media/{H}/../../registry.json")[0] == 404
    assert req(port, "GET", f"/media/{H}/meta.json")[0] == 404


def test_tags_item_detail_and_export_hold_no_media(app):
    port, a = app
    s, b = req(port, "POST", f"/api/tags/{H}", json.dumps(["audioforge", " melody ", ""]), {"X-MI-Token": "t0k"})
    assert json.loads(b)["tags"] == ["audioforge", "melody"]
    item = json.loads(req(port, "GET", f"/api/item/{H}")[1])
    assert item["pack_tokens"]["total"] > 0 and item["name"] == "melody.mp4"
    z = zipfile.ZipFile(io.BytesIO(req(port, "GET", "/api/export.zip")[1]))
    names = z.namelist()
    assert f"{H}/pack.json" in names and f"{H}/tags.json" in names
    assert not any(n.endswith((".jpg", ".mp4", ".wav")) for n in names)


def test_retry_requeues_a_gave_up_item(app):
    port, a = app
    a.w.queue[H] = {"path": "", "attempts": 3, "next_try": 0, "last_error": "x", "added": "t", "gave_up": "t"}
    a.w.save()
    assert req(port, "POST", f"/api/retry/{H}", headers={"X-MI-Token": "t0k"})[0] == 200
    assert a.w.queue[H]["attempts"] == 0 and "gave_up" not in a.w.queue[H]
