"""Tests for media-intel-toolkit deduplication and timestamped transcript search."""

from __future__ import annotations

from pathlib import Path
import pytest

from mediaintel.dedup import (
    find_duplicate_media,
    format_timestamp,
    search_transcript_segments,
    sha256_file,
    summarize_media_corpus,
)


def test_find_duplicate_media_detects_exact_duplicates_and_ignores_unique(tmp_path: Path) -> None:
    payload = b"RIFF_SYNTHETIC_AUDIO_FRAME_123456"
    a = tmp_path / "a.wav"
    b = tmp_path / "sub" / "b.wav"
    c = tmp_path / "unique.wav"
    txt = tmp_path / "notes.txt"
    b.parent.mkdir()
    a.write_bytes(payload)
    b.write_bytes(payload)
    c.write_bytes(b"DIFFERENT_CONTENT")
    txt.write_bytes(payload)  # non-media extension ignored by default

    groups = find_duplicate_media(tmp_path)
    assert len(groups) == 1
    assert groups[0].sha256 == sha256_file(a)
    assert len(groups[0].paths) == 2
    assert groups[0].reclaimable_bytes == len(payload)


def test_summarize_media_corpus_accounts_for_reclaimable_bytes(tmp_path: Path) -> None:
    data = b"\x00\x01\x02" * 50
    (tmp_path / "clip1.mp4").write_bytes(data)
    (tmp_path / "clip2.mp4").write_bytes(data)
    (tmp_path / "clip3.mp4").write_bytes(data)

    summary = summarize_media_corpus(tmp_path)
    assert summary["media_file_count"] == 3
    assert summary["total_bytes"] == len(data) * 3
    assert summary["duplicate_group_count"] == 1
    assert summary["reclaimable_bytes"] == len(data) * 2


def test_find_duplicate_media_rejects_missing_dir(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        find_duplicate_media(tmp_path / "does_not_exist")


def test_format_timestamp_mmss_and_hhmmss() -> None:
    assert format_timestamp(0.0) == "00:00"
    assert format_timestamp(125.9) == "02:05"
    assert format_timestamp(3661.0) == "01:01:01"
    with pytest.raises(ValueError):
        format_timestamp(-1.0)


def test_search_transcript_segments_case_insensitive_with_timestamps() -> None:
    segs = [
        {"start": 12.4, "end": 18.0, "text": "Welcome to South African power flow."},
        {"start": 75.2, "end": 82.0, "text": "Volt-VAr absorption reduces voltage rise."},
        {"start": 130.0, "end": 135.5, "text": "NRS 048-2 upper limit is 1.10 pu."},
    ]
    hits = search_transcript_segments(segs, "volt-var")
    assert len(hits) == 1
    assert hits[0]["timestamp"] == "01:15"
    assert "Volt-VAr" in hits[0]["text"]

    with pytest.raises(ValueError):
        search_transcript_segments(segs, "   ")
