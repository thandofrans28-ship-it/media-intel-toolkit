"""The media-intel app: a local web app over one workspace (standard library only).

Library, upload, queue with progress, pause and resume, search, source-linked answers, tags, usage and
history, export. It binds to 127.0.0.1 by default because the index holds your private media's text.

Two protections for a local server that any web page in your browser could try to reach:
- the Host header must be the address the app is bound to (blocks DNS-rebinding tricks), and
- every request that changes something must carry the session token, which is printed on start and put
  in the page; other sites can't read it, so they can't post uploads or start jobs.
"""
from __future__ import annotations

import html
import io
import json
import re
import secrets
import threading
import urllib.parse
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import budget as B
from . import intel as I
from .ingest import MEDIA_EXT, Workspace
from .jobs import Runner, progress, read_jsonl, usage_summary
from .registry import now

MAX_UPLOAD = 4 * 1024 ** 3
HEX32 = re.compile(r"^[0-9a-f]{32}$")
SAFE_NAME = re.compile(r"[^A-Za-z0-9._ -]+")
APP_HTML = Path(__file__).parent / "app.html"


class App:
    def __init__(self, ws: Path, opts: dict | None = None, workers: int | None = None, token: str | None = None):
        self.w = Workspace(ws, settle_s=0)
        self.runner = Runner(self.w, opts or {}, workers)
        self.token = token or secrets.token_urlsafe(24)
        self.thread: threading.Thread | None = None
        self.last_error: str | None = None

    # ---- jobs -----------------------------------------------------------------------------------------
    def start(self) -> bool:
        if self.thread and self.thread.is_alive():
            return False
        self.runner.resume()

        def go():
            try:
                self.runner.run()
            except Exception as e:  # keep the app alive; show the error in the queue view
                self.last_error = f"{type(e).__name__}: {e}"[:300]
        self.thread = threading.Thread(target=go, daemon=True)
        self.thread.start()
        return True

    def state(self) -> dict:
        q = []
        for h, it in sorted(self.w.queue.items(), key=lambda kv: kv[1]["added"]):
            q.append({"md5": h, "name": self._name(h), "attempts": it["attempts"], "last_error": it["last_error"],
                      "gave_up": bool(it.get("gave_up")), "running": h in self.runner.current,
                      "progress": progress(self.w, h)})
        return {"items": len(self.w.reg.items), "queue": q, "paused": self.runner.paused,
                "running": bool(self.thread and self.thread.is_alive()), "workers": self.runner.workers,
                "error": self.last_error}

    def _name(self, h: str) -> str:
        it = self.w.reg.items.get(h, {})
        return next((c.get("name") for c in it.get("copies", []) if c.get("name")), h[:8])

    def items(self) -> list[dict]:
        out = []
        for h, it in self.w.reg.items.items():
            d = self.w.store / h
            meta = json.loads((d / "meta.json").read_text(encoding="utf-8")) if (d / "meta.json").exists() else {}
            tags = json.loads((d / "tags.json").read_text(encoding="utf-8")) if (d / "tags.json").exists() else []
            rel = json.loads((d / "relevance.json").read_text(encoding="utf-8")) if (d / "relevance.json").exists() else []
            out.append({"md5": h, "name": self._name(h), "mime": it.get("mime"), "copies": len(it.get("copies", [])),
                        "duration_s": meta.get("duration_s"), "thumb": (d / "contact.jpg").exists(),
                        "tags": tags, "projects": [r["project"] for r in rel][:3], "progress": progress(self.w, h)})
        return sorted(out, key=lambda x: x["name"].lower())

    def item(self, h: str) -> dict:
        d = self.w.store / h
        kfs = json.loads((d / "keyframes.json").read_text(encoding="utf-8")) if (d / "keyframes.json").exists() else []
        p = B.pack(self.w.store, h, self.w.reg.items[h])
        card = (d / "card.md").read_text(encoding="utf-8") if (d / "card.md").exists() else ""
        return {"md5": h, "name": self._name(h), "card": card, "keyframes": kfs,
                "pack_tokens": B.pack_tokens(p), "frames_for_ai": p["frames"],
                "stages": {k: v.get("status") for k, v in self.w.reg.items[h]["stages"].items()}}

    def upload(self, name: str, rfile, length: int) -> dict:
        name = SAFE_NAME.sub("_", Path(name).name)[:120] or "upload"
        if Path(name).suffix.lower() not in MEDIA_EXT:
            raise ValueError("not a supported media type")
        if length <= 0 or length > MAX_UPLOAD:
            raise ValueError("file too large or empty")
        inbox = self.w.root / "inbox" / "uploads"
        inbox.mkdir(parents=True, exist_ok=True)
        part = inbox / (name + ".part")
        left = length
        with open(part, "wb") as f:
            while left > 0:
                chunk = rfile.read(min(1 << 20, left))
                if not chunk:
                    break
                f.write(chunk)
                left -= len(chunk)
        if left:
            part.unlink(missing_ok=True)
            raise ValueError("upload was cut short")
        dest = inbox / name
        n = 1
        while dest.exists():
            dest = inbox / f"{Path(name).stem}-{n}{Path(name).suffix}"
            n += 1
        part.rename(dest)
        return self.w.scan([inbox])

    def retry(self, h: str) -> None:
        q = self.w.queue.get(h)
        if q:
            q.update(attempts=0, next_try=0, last_error=None)
            q.pop("gave_up", None)
        else:
            src = self.w.find_source(h)
            self.w.queue[h] = {"path": str(src or ""), "attempts": 0, "next_try": 0, "last_error": None, "added": now()}
        self.w.save()

    def export_zip(self) -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            idx = []
            for h in self.w.reg.items:
                d = self.w.store / h
                for f in ("card.md", "tags.json", "relevance.json"):
                    if (d / f).exists():
                        z.write(d / f, f"{h}/{f}")
                if (d / "meta.json").exists():
                    p = B.pack(self.w.store, h, self.w.reg.items[h])
                    z.writestr(f"{h}/pack.json", json.dumps(p, indent=1, ensure_ascii=False))
                idx.append({"md5": h, "name": self._name(h)})
            z.writestr("index.json", json.dumps(idx, indent=1))
        return buf.getvalue()


def make_handler(app: App, host: str):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json"):
            if isinstance(body, bytes):
                b = body
            else:
                b = (body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(b)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-store")
            if ctype.startswith("text/html"):
                self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; "
                                 "style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(b)

        def _host_ok(self) -> bool:
            port = self.server.server_address[1]  # the real port, also when started on port 0
            return self.headers.get("Host", "") in {f"{host}:{port}", f"localhost:{port}", f"127.0.0.1:{port}"}

        def _token_ok(self) -> bool:
            return secrets.compare_digest(self.headers.get("X-MI-Token", ""), app.token)

        def do_GET(self):
            if not self._host_ok():
                return self._send(403, {"error": "host not allowed"})
            u = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(u.query)
            q = (qs.get("q") or [""])[0][:200]
            p = u.path
            if p == "/":
                page = APP_HTML.read_text(encoding="utf-8").replace("__TOKEN__", html.escape(app.token))
                return self._send(200, page, "text/html; charset=utf-8")
            if p == "/api/state":
                return self._send(200, app.state())
            if p == "/api/items":
                return self._send(200, app.items())
            if p.startswith("/api/item/"):
                h = p.rsplit("/", 1)[-1]
                if not HEX32.match(h) or h not in app.w.reg.items:
                    return self._send(404, {"error": "not found"})
                return self._send(200, app.item(h))
            if p == "/api/search":
                rows = I.search(app.w.db, q, 50) if q.strip() and app.w.db.exists() else []
                return self._send(200, [{"md5": r[0], "name": app._name(r[0]), "t": r[1], "source": r[2],
                                         "snippet": r[3]} for r in rows])
            if p == "/api/ask":
                res = I.ask(app.w.db, app.w.store, q) if q.strip() and app.w.db.exists() else []
                for g in res:
                    g["title"] = app._name(g["md5"])
                return self._send(200, res)
            if p == "/api/usage":
                return self._send(200, usage_summary(app.w.root))
            if p == "/api/history":
                return self._send(200, read_jsonl(app.w.root / "history.jsonl", 200))
            if p == "/api/export.zip":
                return self._send(200, app.export_zip(), "application/zip")
            m = re.match(r"^/media/([0-9a-f]{32})/(contact\.jpg|keyframes/k\d{2}_[0-9.]+\.jpg)$", p)
            if m and m.group(1) in app.w.reg.items:
                f = app.w.store / m.group(1) / m.group(2)
                if f.exists():
                    return self._send(200, f.read_bytes(), "image/jpeg")
            return self._send(404, {"error": "not found"})

        def do_POST(self):
            if not self._host_ok():
                return self._send(403, {"error": "host not allowed"})
            if not self._token_ok():
                return self._send(403, {"error": "missing or wrong token"})
            u = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(u.query)
            p = u.path
            try:
                if p == "/api/upload":
                    n = int(self.headers.get("Content-Length") or 0)
                    return self._send(200, app.upload((qs.get("name") or ["upload"])[0], self.rfile, n))
                if p == "/api/run":
                    return self._send(200, {"started": app.start()})
                if p == "/api/pause":
                    app.runner.pause()
                    return self._send(200, {"paused": True})
                if p == "/api/resume":
                    app.runner.resume()
                    return self._send(200, {"paused": False, "started": app.start()})
                m = re.match(r"^/api/(retry|tags)/([0-9a-f]{32})$", p)
                if m and m.group(2) in app.w.reg.items:
                    h = m.group(2)
                    if m.group(1) == "retry":
                        app.retry(h)
                        return self._send(200, {"queued": True})
                    n = int(self.headers.get("Content-Length") or 0)
                    if n > 10_000:
                        raise ValueError("too many tags")
                    tags = json.loads(self.rfile.read(n) or b"[]")
                    if not isinstance(tags, list):
                        raise ValueError("send a JSON list of tags")
                    tags = sorted({str(t).strip()[:40] for t in tags if str(t).strip()})[:30]
                    (app.w.store / h).mkdir(parents=True, exist_ok=True)
                    (app.w.store / h / "tags.json").write_text(json.dumps(tags), encoding="utf-8")
                    return self._send(200, {"tags": tags})
            except (ValueError, json.JSONDecodeError) as e:
                return self._send(400, {"error": str(e)})
            return self._send(404, {"error": "not found"})

    return H


def serve(ws: Path, host: str = "127.0.0.1", port: int = 8765, opts: dict | None = None,
          workers: int | None = None, token: str | None = None) -> tuple[ThreadingHTTPServer, App]:
    app = App(ws, opts, workers, token)
    srv = ThreadingHTTPServer((host, port), make_handler(app, host))
    return srv, app
