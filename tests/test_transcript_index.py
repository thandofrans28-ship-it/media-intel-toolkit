"""Unit tests for mediaintel.transcript_index SQLite FTS5 searchable transcript DB."""

from __future__ import annotations

from mediaintel.subtitles import SubtitleCue
from mediaintel.transcript_index import TranscriptIndex


def test_transcript_index_bm25_search() -> None:
    idx = TranscriptIndex(":memory:")
    try:
        n = idx.index_cues(
            "lecture_01",
            [
                SubtitleCue(1, 0.0, 3.0, "South African power grids operate at 50 hertz."),
                SubtitleCue(2, 3.1, 6.5, "Battery energy storage mitigates evening peak demand."),
                SubtitleCue(3, 6.6, 9.0, "Solar photovoltaic hosting capacity depends on feeder impedance."),
            ],
        )
        assert n == 3
        hits = idx.search("battery storage")
        assert len(hits) == 1
        assert hits[0]["media_id"] == "lecture_01"
        assert hits[0]["cue_index"] == 2
        assert hits[0]["start_s"] == 3.1
    finally:
        idx.close()
