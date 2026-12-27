"""Google Drive ingestion without downloading what you already have.

Drive reports an MD5 for every uploaded file. The registry is keyed by MD5 too, so a Drive file whose
hash is already known is recorded as another copy and never downloaded. Only new content is fetched,
then checked against Drive's MD5 before it enters the queue.

Authentication: pass an OAuth access token (`MI_DRIVE_TOKEN`) with the drive.readonly scope, from your
own Google Cloud project or `gcloud auth print-access-token`. The token is read from the environment and
never written to disk or logs. Read-only: nothing in Drive is moved, renamed, shared or deleted.
"""
from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
from pathlib import Path

from .ingest import MEDIA_EXT, Workspace
from .registry import md5_file, now

API = os.environ.get("MI_DRIVE_API", "https://www.googleapis.com/drive/v3")
FIELDS = "nextPageToken,files(id,name,mimeType,size,md5Checksum,modifiedTime)"
HEX32 = re.compile(r"^[0-9a-f]{32}$")


def _validate_api_url(url: str) -> None:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme == "https" and parsed.netloc:
        return
    if parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "localhost"):
        return
    raise ValueError(f"Unsupported or insecure Drive API URL scheme/host: {url!r}")


def _get(url: str, token: str):
    _validate_api_url(url)
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    return urllib.request.urlopen(req, timeout=60)


def list_folder(folder_id: str, token: str, api: str = API) -> list[dict]:
    if not folder_id.replace("-", "").replace("_", "").isalnum():
        raise ValueError("folder id should be letters, digits, - or _")
    out, page = [], None
    while True:
        q = {"q": f"'{folder_id}' in parents and trashed = false", "fields": FIELDS, "pageSize": "1000"}
        if page:
            q["pageToken"] = page
        with _get(f"{api}/files?{urllib.parse.urlencode(q)}", token) as r:
            data = json.loads(r.read())
        out += data.get("files", [])
        page = data.get("nextPageToken")
        if not page:
            return out


def ingest_drive(w: Workspace, folder_id: str, token: str, api: str = API, max_mb: int = 2048,
                 dry_run: bool = False) -> dict:
    inbox = w.root / "inbox" / "drive"
    inbox.mkdir(parents=True, exist_ok=True)
    st = {"listed": 0, "known_no_download": 0, "downloaded": 0, "skipped_type": 0, "too_big": 0,
          "no_md5": 0, "invalid_md5": 0, "mismatch": 0, "bytes_saved": 0, "bytes_downloaded": 0}
    for f in list_folder(folder_id, token, api):
        st["listed"] += 1
        ext = Path(f["name"]).suffix.lower()
        if ext not in MEDIA_EXT:
            st["skipped_type"] += 1
            continue
        h, size = f.get("md5Checksum"), int(f.get("size") or 0)
        if not h:
            st["no_md5"] += 1  # Google Docs and shortcuts have no MD5
            continue
        if not isinstance(h, str) or not HEX32.match(h.lower()):
            st["invalid_md5"] += 1
            continue
        h = h.lower()
        copy = {"kind": "drive", "drive_id": f["id"], "name": f["name"], "modified": f.get("modifiedTime")}
        if h in w.reg.items:
            w.reg.add_copy(h, copy, mime=f.get("mimeType", ""), size=size)
            st["known_no_download"] += 1
            st["bytes_saved"] += size
            continue
        if size > max_mb * 1024 * 1024:
            st["too_big"] += 1
            continue
        if dry_run:
            continue
        dest = inbox / f"{h}{ext}"
        part = dest.with_suffix(dest.suffix + ".part")
        with _get(f"{api}/files/{urllib.parse.quote(str(f['id']), safe='')}?alt=media", token) as r, open(part, "wb") as o:
            while chunk := r.read(1 << 20):
                o.write(chunk)
        got = md5_file(part)
        if got != h:
            part.unlink()
            st["mismatch"] += 1
            continue
        os.replace(part, dest)
        st["downloaded"] += 1
        st["bytes_downloaded"] += size
        w.reg.add_copy(h, copy, mime=f.get("mimeType", ""), size=size)
        w.reg.add_copy(h, {"kind": "local", "path": str(dest), "name": f["name"]})
        if h not in w.queue:
            w.queue[h] = {"path": str(dest), "attempts": 0, "next_try": 0, "last_error": None, "added": now()}
    w.save()
    return st
