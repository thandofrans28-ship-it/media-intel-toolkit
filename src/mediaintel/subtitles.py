"""Zero-dependency SRT and WebVTT subtitle export utilities for media-intel-toolkit."""

from __future__ import annotations

from typing import Any, Iterable


def _format_cue_time(seconds: float, *, decimal_sep: str) -> str:
    """Format non-negative seconds as HH:MM:SS,mmm (SRT) or HH:MM:SS.mmm (VTT)."""
    if seconds < 0:
        raise ValueError("timestamp seconds must be non-negative")
    total_ms = int(round(seconds * 1000))
    hrs, rem = divmod(total_ms, 3_600_000)
    mins, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1_000)
    return f"{hrs:02d}:{mins:02d}:{secs:02d}{decimal_sep}{ms:03d}"


def _validate_segments(segments: Iterable[dict[str, Any]]) -> list[tuple[float, float, str]]:
    cleaned: list[tuple[float, float, str]] = []
    for idx, seg in enumerate(segments):
        start = float(seg.get("start", 0.0))
        end = float(seg.get("end", start))
        text = str(seg.get("text", "")).strip()
        if start < 0 or end < 0:
            raise ValueError(f"Segment {idx} has negative timestamp: start={start}, end={end}")
        if end < start:
            raise ValueError(f"Segment {idx} ends before it starts: start={start}, end={end}")
        if not text:
            continue
        cleaned.append((start, end, text))
    return cleaned


def export_srt(segments: Iterable[dict[str, Any]]) -> str:
    """Render timestamped transcript segments as standard SubRip (.srt) text."""
    cues = _validate_segments(segments)
    blocks: list[str] = []
    for i, (start, end, text) in enumerate(cues, start=1):
        t0 = _format_cue_time(start, decimal_sep=",")
        t1 = _format_cue_time(end, decimal_sep=",")
        blocks.append(f"{i}\n{t0} --> {t1}\n{text}")
    return ("\n\n".join(blocks) + "\n") if blocks else ""


def export_vtt(segments: Iterable[dict[str, Any]]) -> str:
    """Render timestamped transcript segments as standard WebVTT (.vtt) text."""
    cues = _validate_segments(segments)
    blocks: list[str] = ["WEBVTT"]
    for start, end, text in cues:
        t0 = _format_cue_time(start, decimal_sep=".")
        t1 = _format_cue_time(end, decimal_sep=".")
        blocks.append(f"{t0} --> {t1}\n{text}")
    return "\n\n".join(blocks) + "\n"
