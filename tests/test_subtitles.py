"""Unit tests for mediaintel.subtitles SRT/VTT rendering, parsing, and QC validation."""

from __future__ import annotations

from mediaintel.subtitles import SubtitleCue, parse_srt, render_srt, render_vtt, validate_subtitles


def test_srt_roundtrip_and_vtt_header() -> None:
    cues = [
        SubtitleCue(1, 0.0, 2.5, "Welcome to South African power systems."),
        SubtitleCue(2, 2.6, 5.1, "Grid frequency is 50 Hz."),
    ]
    srt = render_srt(cues)
    parsed = parse_srt(srt)
    assert len(parsed) == 2
    assert parsed[0].text == cues[0].text
    assert parsed[1].start_s == 2.6

    vtt = render_vtt(cues)
    assert vtt.startswith("WEBVTT\n\n00:00:00.000 --> 00:00:02.500")

    qc = validate_subtitles(parsed)
    assert qc.passed is True
    assert qc.overlaps == []


def test_subtitle_qc_catches_overlaps_and_high_cps() -> None:
    bad_cues = [
        SubtitleCue(1, 0.0, 2.0, "Normal caption."),
        SubtitleCue(2, 1.5, 2.0, "This caption is way too long for half a second of screen time!"),
    ]
    qc = validate_subtitles(bad_cues, max_cps_limit=22.0)
    assert qc.passed is False
    assert (1, 2) in qc.overlaps
    assert 2 in qc.too_fast_cues
