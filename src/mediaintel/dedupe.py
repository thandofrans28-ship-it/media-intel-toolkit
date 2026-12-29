"""Media Asset Deduplication & Acoustic Energy Fingerprinting for media-intel-toolkit.

Provides:
- Exact byte-level SHA-256 duplicate detection across a media directory tree,
  reporting duplicate groups and reclaimable storage bytes.
- Lightweight pure-Python 16-bit PCM WAV acoustic RMS energy envelope
  fingerprinting + cosine similarity to flag near-duplicate / re-leveled audio
  clips without external dependencies.
"""

from __future__ import annotations

import hashlib
import math
import struct
import wave
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class DuplicateGroup:
    sha256: str
    size_bytes: int
    paths: list[str]

    @property
    def reclaimable_bytes(self) -> int:
        return self.size_bytes * max(0, len(self.paths) - 1)


def sha256_file(path: Path, chunk_size: int = 65536) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(chunk_size):
            h.update(chunk)
    return h.hexdigest()


def find_exact_duplicates(
    root: Path | str,
    extensions: tuple[str, ...] = (".wav", ".mp3", ".mp4", ".mkv", ".mov", ".srt", ".vtt"),
) -> tuple[list[DuplicateGroup], int]:
    """Scan a directory tree for exact SHA-256 duplicate media assets."""
    base = Path(root)
    ext_set = {e.lower() for e in extensions}

    # Pre-group by file size so unique-sized files never need hashing
    by_size: dict[int, list[Path]] = {}
    for p in sorted(base.rglob("*")):
        if p.is_file() and (not ext_set or p.suffix.lower() in ext_set):
            by_size.setdefault(p.stat().st_size, []).append(p)

    groups: list[DuplicateGroup] = []
    reclaimable = 0
    for size, files in sorted(by_size.items()):
        if len(files) < 2:
            continue
        by_hash: dict[str, list[Path]] = {}
        for f in files:
            by_hash.setdefault(sha256_file(f), []).append(f)
        for digest, matched in sorted(by_hash.items()):
            if len(matched) >= 2:
                grp = DuplicateGroup(
                    sha256=digest,
                    size_bytes=size,
                    paths=[str(m) for m in matched],
                )
                groups.append(grp)
                reclaimable += grp.reclaimable_bytes

    return groups, reclaimable


def wav_energy_fingerprint(path: Path | str, bins: int = 32) -> list[float]:
    """Compute a normalized L2 RMS energy-envelope vector for a 16-bit PCM WAV file."""
    if bins <= 0:
        raise ValueError("bins must be positive")
    with wave.open(str(path), "rb") as wf:
        if wf.getsampwidth() != 2:
            raise ValueError("Only 16-bit PCM WAV files are supported")
        n_channels = wf.getnchannels()
        raw = wf.readframes(wf.getnframes())
    if not raw:
        return [0.0] * bins

    total_samples = len(raw) // 2
    samples = struct.unpack(f"<{total_samples}h", raw)
    mono = samples[::n_channels] if n_channels > 1 else samples
    n = len(mono)
    vec: list[float] = []
    for b in range(bins):
        lo = (b * n) // bins
        hi = max(lo + 1, ((b + 1) * n) // bins)
        seg = mono[lo:hi]
        rms = math.sqrt(sum(s * s for s in seg) / len(seg)) if seg else 0.0
        vec.append(rms)

    norm = math.sqrt(sum(v * v for v in vec))
    return [v / norm for v in vec] if norm > 0 else [0.0] * bins


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if len(a) != len(b):
        raise ValueError("Fingerprint vectors must have equal length")
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return max(-1.0, min(1.0, dot / (na * nb)))
