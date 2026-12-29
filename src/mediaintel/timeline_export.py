"""Timeline & NLE Marker Exporters (Audacity Labels TSV & CMX 3600 EDL).

Converts timestamped chapter/segment markers into standard post-production
formats usable in Audacity, DaVinci Resolve, and Premiere Pro.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TimelineMarker:
    start_s: float
    end_s: float
    label: str

    def __post_init__(self) -> None:
        if self.start_s < 0 or self.end_s < self.start_s:
            raise ValueError("Invalid marker time range")


def seconds_to_smpte(seconds: float, fps: int = 25) -> str:
    """Convert non-negative seconds to non-drop-frame SMPTE HH:MM:SS:FF timecode."""
    if seconds < 0 or fps <= 0:
        raise ValueError("seconds must be >= 0 and fps > 0")
    total_frames = int(round(seconds * fps))
    ff = total_frames % fps
    total_sec = total_frames // fps
    ss = total_sec % 60
    mm = (total_sec // 60) % 60
    hh = total_sec // 3600
    return f"{hh:02d}:{mm:02d}:{ss:02d}:{ff:02d}"


def export_audacity_labels(markers: list[TimelineMarker]) -> str:
    """Export markers as Audacity tab-separated label track (start\\tend\\tlabel)."""
    lines = [
        f"{m.start_s:.6f}\t{m.end_s:.6f}\t{m.label.replace(chr(9), ' ').replace(chr(10), ' ')}"
        for m in markers
    ]
    return "\n".join(lines) + ("\n" if lines else "")


def export_cmx3600_edl(markers: list[TimelineMarker], title: str = "MEDIAINTEL_TIMELINE", fps: int = 25) -> str:
    """Export markers as a CMX 3600 Edit Decision List (EDL) for NLE import."""
    out = [f"TITLE: {title}", "FCM: NON-DROP FRAME", ""]
    for idx, m in enumerate(markers, start=1):
        tc_in = seconds_to_smpte(m.start_s, fps=fps)
        tc_out = seconds_to_smpte(m.end_s, fps=fps)
        out.append(f"{idx:03d}  AX       V     C        {tc_in} {tc_out} {tc_in} {tc_out}")
        out.append(f"* FROM CLIP NAME: {m.label}")
    return "\n".join(out) + "\n"
