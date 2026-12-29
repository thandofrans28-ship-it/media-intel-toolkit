"""Unit tests for Audacity TSV & CMX 3600 EDL timeline marker exporters."""

from __future__ import annotations

import unittest

from mediaintel.timeline_export import (
    TimelineMarker,
    export_audacity_labels,
    export_cmx3600_edl,
    seconds_to_smpte,
)


class TestTimelineExport(unittest.TestCase):
    def test_smpte_timecode_conversion_25fps(self) -> None:
        self.assertEqual(seconds_to_smpte(0.0, fps=25), "00:00:00:00")
        self.assertEqual(seconds_to_smpte(65.2, fps=25), "00:01:05:05")
        self.assertEqual(seconds_to_smpte(3661.0, fps=25), "01:01:01:00")

    def test_audacity_and_edl_exports(self) -> None:
        markers = [
            TimelineMarker(0.0, 12.5, "Intro"),
            TimelineMarker(12.5, 45.0, "Main Demo"),
        ]
        tsv = export_audacity_labels(markers)
        self.assertIn("0.000000\t12.500000\tIntro", tsv)
        self.assertIn("12.500000\t45.000000\tMain Demo", tsv)

        edl = export_cmx3600_edl(markers, title="DEMO_CUT", fps=25)
        self.assertIn("TITLE: DEMO_CUT", edl)
        self.assertIn("001  AX       V     C        00:00:00:00 00:00:12:12", edl)
        self.assertIn("* FROM CLIP NAME: Main Demo", edl)


if __name__ == "__main__":
    unittest.main()
