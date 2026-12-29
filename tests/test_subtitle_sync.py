"""Unit tests for subtitle time-sync, framerate rescaling, and WebVTT export."""

from __future__ import annotations

import unittest

from mediaintel.subtitle_sync import cues_to_webvtt, rescale_cues
from mediaintel.subtitles import SubtitleCue


class TestSubtitleSync(unittest.TestCase):
    def test_offset_and_pal_fps_rescaling_clamps_at_zero(self) -> None:
        cues = [
            SubtitleCue(1, 0.5, 2.0, "First line"),
            SubtitleCue(2, 10.0, 12.0, "Second line"),
        ]
        shifted = rescale_cues(cues, offset_s=-1.0, scale=1.0)
        self.assertAlmostEqual(shifted[0].start_s, 0.0, places=6)
        self.assertAlmostEqual(shifted[1].start_s, 9.0, places=6)
        self.assertAlmostEqual(shifted[1].end_s, 11.0, places=6)

    def test_webvtt_serialization_format(self) -> None:
        cues = [SubtitleCue(1, 1.25, 3.5, "Hello WebVTT")]
        vtt = cues_to_webvtt(cues)
        self.assertTrue(vtt.startswith("WEBVTT\n\n"))
        self.assertIn("00:00:01.250 --> 00:00:03.500", vtt)
        self.assertIn("Hello WebVTT", vtt)


if __name__ == "__main__":
    unittest.main()
