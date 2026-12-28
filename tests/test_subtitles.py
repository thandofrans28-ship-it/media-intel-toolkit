"""Unit tests for SRT and WebVTT subtitle export."""

import pytest

from mediaintel.subtitles import export_srt, export_vtt


def test_export_srt_standard_and_millisecond_rounding():
    segments = [
        {"start": 0.0, "end": 2.5, "text": "Welcome to South Africa."},
        {"start": 65.9996, "end": 3661.25, "text": "  Three-phase power flow.  "},
        {"start": 3662.0, "end": 3663.0, "text": "   "},  # blank skipped
    ]
    out = export_srt(segments)
    assert out == (
        "1\n"
        "00:00:00,000 --> 00:00:02,500\n"
        "Welcome to South Africa.\n\n"
        "2\n"
        "00:01:06,000 --> 01:01:01,250\n"
        "Three-phase power flow.\n"
    )


def test_export_vtt_standard():
    segments = [
        {"start": 1.25, "end": 4.5, "text": "Line one"},
        {"start": 5.0, "end": 8.125, "text": "Line two"},
    ]
    out = export_vtt(segments)
    assert out == (
        "WEBVTT\n\n"
        "00:00:01.250 --> 00:00:04.500\n"
        "Line one\n\n"
        "00:00:05.000 --> 00:00:08.125\n"
        "Line two\n"
    )


def test_export_empty_segments():
    assert export_srt([]) == ""
    assert export_vtt([]) == "WEBVTT\n"


def test_export_rejects_negative_or_inverted_timestamps():
    with pytest.raises(ValueError, match="negative"):
        export_srt([{"start": -1.0, "end": 2.0, "text": "bad"}])
    with pytest.raises(ValueError, match="ends before"):
        export_vtt([{"start": 5.0, "end": 4.0, "text": "bad"}])
