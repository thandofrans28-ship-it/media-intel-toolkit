"""Zero-dependency SRT & WebVTT subtitle generation, parsing, and QC validation.

Supports automated captioning pipelines (Voice Studio, Animation Studio, faster-whisper)
with reading-speed (characters/sec) and timestamp-overlap checks.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class SubtitleCue:
    index: int
    start_s: float
    end_s: float
    text: str


@dataclass(frozen=True)
class SubtitleQCReport:
    cue_count: int
    overlaps: list[tuple[int, int]]
    max_cps: float
    too_fast_cues: list[int]
    passed: bool


def format_timestamp(seconds: float, *, vtt: bool = False) -> str:
    if seconds < 0:
        raise ValueError("Timestamp cannot be negative")
    total_ms = int(round(seconds * 1000.0))
    ms = total_ms % 1000
    total_s = total_ms // 1000
    sec = total_s % 60
    total_m = total_s // 60
    mins = total_m % 60
    hrs = total_m // 60
    sep = "." if vtt else ","
    return f"{hrs:02d}:{mins:02d}:{sec:02d}{sep}{ms:03d}"


def render_srt(cues: list[SubtitleCue]) -> str:
    blocks = []
    for idx, cue in enumerate(cues, 1):
        blocks.append(
            f"{idx}\n{format_timestamp(cue.start_s)} --> {format_timestamp(cue.end_s)}\n{cue.text.strip()}"
        )
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def render_vtt(cues: list[SubtitleCue]) -> str:
    blocks = ["WEBVTT"]
    for cue in cues:
        blocks.append(
            f"{format_timestamp(cue.start_s, vtt=True)} --> {format_timestamp(cue.end_s, vtt=True)}\n{cue.text.strip()}"
        )
    return "\n\n".join(blocks) + "\n"


_TS_RE = re.compile(r"(\d{2}):(\d{2}):(\d{2})[,.](\d{3})")


def _parse_ts(ts: str) -> float:
    m = _TS_RE.fullmatch(ts.strip())
    if not m:
        raise ValueError(f"Invalid timestamp: {ts}")
    h, mi, s, ms = (int(g) for g in m.groups())
    return h * 3600.0 + mi * 60.0 + s + ms / 1000.0


def parse_srt(content: str) -> list[SubtitleCue]:
    cues: list[SubtitleCue] = []
    blocks = [b.strip() for b in re.split(r"\r?\n\r?\n", content.strip()) if b.strip()]
    for idx, block in enumerate(blocks, 1):
        lines = block.splitlines()
        if len(lines) < 2:
            continue
        ts_line_idx = 1 if "-->" in lines[1] else 0
        start_str, end_str = [p.strip() for p in lines[ts_line_idx].split("-->", 1)]
        text = "\n".join(lines[ts_line_idx + 1 :]).strip()
        cues.append(SubtitleCue(index=idx, start_s=_parse_ts(start_str), end_s=_parse_ts(end_str), text=text))
    return cues


def validate_subtitles(cues: list[SubtitleCue], *, max_cps_limit: float = 22.0) -> SubtitleQCReport:
    """Validate cue ordering, overlaps, and reading speed (characters per second)."""
    overlaps: list[tuple[int, int]] = []
    too_fast: list[int] = []
    max_cps = 0.0

    for i, cue in enumerate(cues):
        dur = cue.end_s - cue.start_s
        if dur <= 0:
            overlaps.append((cue.index, cue.index))
        else:
            cps = len(cue.text.replace("\n", " ")) / dur
            if cps > max_cps:
                max_cps = cps
            if cps > max_cps_limit:
                too_fast.append(cue.index)
        if i > 0 and cue.start_s < cues[i - 1].end_s - 1e-6:
            overlaps.append((cues[i - 1].index, cue.index))

    return SubtitleQCReport(
        cue_count=len(cues),
        overlaps=overlaps,
        max_cps=round(max_cps, 2),
        too_fast_cues=too_fast,
        passed=(not overlaps and not too_fast),
    )
