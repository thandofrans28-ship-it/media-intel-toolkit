"""Defensive security regression tests for mediaintel.drive (CWE-22 & URL scheme validation)."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from mediaintel.drive import _validate_api_url, ingest_drive
from mediaintel.ingest import Workspace


class _MaliciousDrive(BaseHTTPRequestHandler):
    files = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        body = json.dumps({"files": self.files}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def test_drive_rejects_path_traversal_md5(tmp_path):
    _MaliciousDrive.files = [
        {"id": "evil1", "name": "clip.mp4", "mimeType": "video/mp4", "size": "12", "md5Checksum": "../../escape"},
        {"id": "evil2", "name": "clip2.mp4", "mimeType": "video/mp4", "size": "12", "md5Checksum": "not-a-hex-md5"},
    ]
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _MaliciousDrive)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        w = Workspace(tmp_path / "ws")
        st = ingest_drive(w, "folder_sec", "tok", api=f"http://127.0.0.1:{srv.server_address[1]}")
    finally:
        srv.shutdown()

    assert st["invalid_md5"] == 2
    assert st["downloaded"] == 0
    assert not (tmp_path / "escape.mp4").exists()


@pytest.mark.parametrize(
    "bad_url",
    [
        "file:///etc/passwd",
        "ftp://example.com/drive",
        "http://example.com/drive/v3",
        "javascript:alert(1)",
    ],
)
def test_drive_rejects_unsafe_api_schemes(bad_url):
    with pytest.raises(ValueError, match="Unsupported or insecure Drive API URL"):
        _validate_api_url(bad_url)


@pytest.mark.parametrize(
    "good_url",
    [
        "https://www.googleapis.com/drive/v3/files",
        "http://127.0.0.1:8765/files",
        "http://localhost:8765/files",
    ],
)
def test_drive_accepts_safe_api_urls(good_url):
    _validate_api_url(good_url)
