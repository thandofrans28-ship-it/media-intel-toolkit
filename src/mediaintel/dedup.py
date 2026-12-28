"""Content deduplication and timestamped transcript search for media-intel-toolkit.

Provides zero-external-dependency, privacy-preserving local utilities:
- Streaming SHA-256 file hashing & duplicate-group detection (`find_duplicate_media`)
- Timestamped transcript segment search with `mm:ss` formatting (`search_transcript_segments`)
- Corpus storage & reclaimable-space summary (`summarize_media_corpus`)
"""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable

MEDIA_EXTENSIONS: frozenset[str] = frozenset({
    ".mp4", ".mkv", ".mov", ".webm", ".avi",
    ".mp3", ".wav", ".flac", ".m4a", ".ogg", ".opus",
    ".png", ".jpg", ".jpeg", ".webp",
})


def sha256_file(path: Path, chunk_size: int = 65_536) -> str:
    """Compute hex SHA-256 of a file using bounded memory streaming."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


@dataclass(frozen=True)
class DuplicateGroup:
    sha256: str
    size_bytes: int
    paths: tuple[str, ...]

    @property
    def reclaimable_bytes(self) -> int:
        return self.size_bytes * max(0, len(self.paths) - 1)


def find_duplicate_media(
    root: Path,
    *,
    extensions: frozenset[str] = MEDIA_EXTENSIONS,
) -> list[DuplicateGroup]:
    """Identify exact duplicate media files under `root` via size pre-filtering + streaming SHA-256."""
    if not root.exists() or not root.is_dir():
        raise ValueError(f"Directory does not exist: {root}")

    by_size: dict[int, list[Path]] = {}
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        if extensions and p.suffix.lower() not in extensions:
            continue
        size = p.stat().st_size
        by_size.setdefault(size, []).append(p)

    by_hash: dict[str, tuple[int, list[str]]] = {}
    for size, files in by_size.items():
        if len(files) < 2:
            continue
        for f in files:
            digest = sha256_file(f)
            if digest not in by_hash:
                by_hash[digest] = (size, [])
            by_hash[digest][1].append(str(f))

    groups = [
        DuplicateGroup(sha256=digest, size_bytes=size, paths=tuple(paths))
        for digest, (size, paths) in by_hash.items()
        if len(paths) >= 2
    ]
    return sorted(groups, key=lambda g: (-g.reclaimable_bytes, g.sha256))


def summarize_media_corpus(root: Path, *, extensions: frozenset[str] = MEDIA_EXTENSIONS) -> dict[str, Any]:
    """Return file count, total bytes, duplicate groups, and reclaimable duplicate bytes."""
    files = [
        p for p in root.rglob("*")
        if p.is_file() and (not extensions or p.suffix.lower() in extensions)
    ]
    total_bytes = sum(p.stat().st_size for p in files)
    dups = find_duplicate_media(root, extensions=extensions)
    reclaimable = sum(g.reclaimable_bytes for g in dups)
    return {
        "root": str(root),
        "media_file_count": len(files),
        "total_bytes": total_bytes,
        "duplicate_group_count": len(dups),
        "reclaimable_bytes": reclaimable,
        "groups": [asdict(g) for g in dups],
    }


def format_timestamp(seconds: float) -> str:
    """Format non-negative seconds as HH:MM:SS or MM:SS."""
    if seconds < 0:
        raise ValueError("seconds must be non-negative")
    whole = int(seconds)
    hrs, rem = divmod(whole, 3600)
    mins, secs = divmod(rem, 60)
    if hrs > 0:
        return f"{hrs:02d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


def search_transcript_segments(
    segments: Iterable[dict[str, Any]],
    query: str,
) -> list[dict[str, Any]]:
    """Case-insensitive substring search over timestamped transcript segments (`start`, `end`, `text`)."""
    q = query.strip().lower()
    if not q:
        raise ValueError("query must be non-empty")

    hits: list[dict[str, Any]] = []
    for idx, seg in enumerate(segments):
        text = str(seg.get("text", ""))
        if q in text.lower():
            start = float(seg.get("start", 0.0))
            end = float(seg.get("end", start))
            hits.append({
                "index": idx,
                "start": start,
                "end": end,
                "timestamp": format_timestamp(start),
                "text": text.strip(),
            })
    return hits
