"""Unit tests for mediaintel.chapters silence-gap segmentation & YouTube formatter."""

from __future__ import annotations

from mediaintel.chapters import format_youtube_chapters, segment_chapters_from_cues
from mediaintel.subtitles import SubtitleCue


def test_chapter_segmentation_and_youtube_format() -> None:
    cues = [
        SubtitleCue(1, 0.0, 4.0, "Introduction to 50 Hz Grids"),
        SubtitleCue(2, 4.5, 9.0, "Continuity within intro."),
        SubtitleCue(3, 12.0, 16.0, "Battery Storage Dispatch"),
        SubtitleCue(4, 16.2, 20.0, "Details on LFP cycling."),
    ]
    chapters = segment_chapters_from_cues(cues, min_gap_s=2.0)
    assert len(chapters) == 2
    assert chapters[0].start_s == 0.0
    assert chapters[1].start_s == 12.0
    yt = format_youtube_chapters(chapters)
    assert "00:00 Introduction to 50 Hz Grids" in yt
    assert "00:12 Battery Storage Dispatch" in yt
