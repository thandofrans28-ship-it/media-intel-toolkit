"""A small local search page (standard library only). Binds to 127.0.0.1 by default: the index holds your
private media's text, so it is never served on a network interface unless you pass --host yourself."""
from __future__ import annotations

import html
import json
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import intel as I

PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>media-intel search</title>
<style>body{{font:16px/1.5 system-ui,sans-serif;max-width:860px;margin:2rem auto;padding:0 1rem;color:#111}}
input{{font:inherit;width:70%;padding:.5rem}}button{{font:inherit;padding:.5rem 1rem}}li{{margin:.6rem 0}}
code{{background:#f2f2f2;padding:0 .3rem}}.src{{color:#555;font-size:.85em}}mark{{background:#ffe58a}}
@media (prefers-color-scheme:dark){{body{{background:#111;color:#eee}}code{{background:#222}}.src{{color:#aaa}}}}</style>
<h1>Search your media</h1>
<form><label for=q>Words to find</label><br><input id=q name=q value="{q}" autofocus> <button>Search</button></form>
<p class=src>{n}</p><ol>{rows}</ol>"""


def make_handler(db: Path, store: Path):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):  # quiet
            pass

        def _send(self, code, body, ctype="text/html; charset=utf-8"):
            b = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(b)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            u = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(u.query)
            q = (qs.get("q") or [""])[0][:200]
            if u.path == "/api/search":
                rows = I.search(db, q, 50) if q.strip() else []
                return self._send(200, json.dumps([{"md5": r[0], "t": r[1], "source": r[2], "snippet": r[3]} for r in rows]),
                                  "application/json")
            if u.path.startswith("/card/"):
                h = u.path.split("/")[-1]
                f = store / h / "card.md"
                if len(h) != 32 or not all(c in "0123456789abcdef" for c in h) or not f.exists():
                    return self._send(404, "not found", "text/plain")
                return self._send(200, f"<pre style='white-space:pre-wrap'>{html.escape(f.read_text())}</pre>")
            if u.path != "/":
                return self._send(404, "not found", "text/plain")
            rows = I.search(db, q, 50) if q.strip() else []
            items = []
            for h, t, src, snip, _ in rows:
                s = html.escape(snip).replace("[", "<mark>").replace("]", "</mark>")
                when = f"{t:.0f}s" if t is not None else "-"
                items.append(f"<li>{s}<br><span class=src>{src} at {when} · <a href='/card/{h}'>{h[:8]}</a></span>")
            n = f"{len(rows)} result(s)" if q else "Search speech, on-screen text and notes. Results link to the source card with a timestamp."
            self._send(200, PAGE.format(q=html.escape(q), n=n, rows="".join(items)))
    return H


def serve(db: Path, store: Path, host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), make_handler(db, store))
