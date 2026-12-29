"""Subtitle Time-Sync, Framerate Drift Rescaling & SRT-to-WebVTT Converter."""

from __future__ import annotations

from mediaintel.subtitles import SubtitleCue


def rescale_cues(
    cues: list[SubtitleCue],
    *,
    offset_s: float = 0.0,
    scale: float = 1.0,
) -> list[SubtitleCue]:
    """Shift and/or linearly rescale subtitle timestamps (t' = max(0, scale * t + offset_s))."""
    if scale <= 0:
        raise ValueError("scale must be positive")
    out: list[SubtitleCue] = []
    for c in cues:
        new_start = max(0.0, c.start_s * scale + offset_s)
        new_end = max(new_start + 0.05, c.end_s * scale + offset_s)
        out.append(SubtitleCue(index=c.index, start_s=new_start, end_s=new_end, text=c.text))
    return out


def _fmt_vtt_ts(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    ms = ms_total % 1000
    s_total = ms_total // 1000
    ss = s_total % 60
    mm = (s_total // 60) % 60
    hh = s_total // 3600
    return f"{hh:02d}:{mm:02d}:{ss:02d}.{ms:03d}"


def cues_to_webvtt(cues: list[SubtitleCue]) -> str:
    """Serialize SubtitleCue list into valid WebVTT (WEBVTT header + dot-ms timestamps)."""
    blocks = ["WEBVTT", ""]
    for c in cues:
        blocks.append(f"{_fmt_vtt_ts(c.start_s)} --> {_fmt_vtt_ts(c.end_s)}")
        blocks.append(c.text)
        blocks.append("")
    return "\n".join(blocks)
