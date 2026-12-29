"""Silence-gap chapter segmentation & YouTube chapter formatter for media-intel-toolkit."""

from __future__ import annotations

from dataclasses import dataclass

from mediaintel.subtitles import SubtitleCue


@dataclass(frozen=True)
class ChapterMarker:
    index: int
    start_s: float
    title: str


def segment_chapters_from_cues(
    cues: list[SubtitleCue],
    *,
    min_gap_s: float = 2.0,
    max_title_chars: int = 48,
) -> list[ChapterMarker]:
    """Group consecutive subtitle cues into chapters whenever a pause >= min_gap_s occurs."""
    if not cues:
        return []
    chapters: list[ChapterMarker] = []
    chap_idx = 1
    first_text = " ".join(cues[0].text.split())[:max_title_chars]
    chapters.append(ChapterMarker(index=chap_idx, start_s=round(cues[0].start_s, 3), title=first_text))

    for i in range(1, len(cues)):
        gap = cues[i].start_s - cues[i - 1].end_s
        if gap >= min_gap_s:
            chap_idx += 1
            title = " ".join(cues[i].text.split())[:max_title_chars]
            chapters.append(ChapterMarker(index=chap_idx, start_s=round(cues[i].start_s, 3), title=title))
    return chapters


def format_youtube_chapters(chapters: list[ChapterMarker]) -> str:
    """Render standard MM:SS or HH:MM:SS chapter list."""
    lines = []
    for ch in chapters:
        total_s = int(round(ch.start_s))
        h = total_s // 3600
        m = (total_s % 3600) // 60
        s = total_s % 60
        ts = f"{h}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"
        lines.append(f"{ts} {ch.title}")
    return "\n".join(lines)
