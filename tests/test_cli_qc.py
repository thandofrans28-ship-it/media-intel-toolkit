"""CLI tests for `mediaintel qc` batch WAV/SRT quality-control subcommand."""

from __future__ import annotations

import contextlib
import io
import json
import math
import struct
import tempfile
import unittest
import wave
from pathlib import Path

from mediaintel.cli import main


def _write_sine_wav(path: Path, amp: float = 0.5, sample_rate: int = 8000, duration_s: float = 0.25) -> None:
    n = int(sample_rate * duration_s)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(n):
            v = int(max(-32768, min(32767, round(amp * 32767 * math.sin(2.0 * math.pi * 440.0 * i / sample_rate)))))
            frames.extend(struct.pack("<h", v))
        wf.writeframes(bytes(frames))


class TestCliQc(unittest.TestCase):
    def test_qc_json_pass_on_clean_assets(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _write_sine_wav(root / "clean.wav", amp=0.5)
            (root / "clean.srt").write_text(
                "1\n00:00:00,000 --> 00:00:02,000\nClean subtitle line.\n",
                encoding="utf-8",
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = main(["qc", str(root), "--json"])
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertTrue(payload["all_passed"])
            self.assertEqual(payload["wav_count"], 1)
            self.assertEqual(payload["srt_count"], 1)

    def test_qc_fails_on_fast_subtitles(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "fast.srt").write_text(
                "1\n00:00:00,000 --> 00:00:00,500\nThis subtitle has way too many characters for half a second.\n",
                encoding="utf-8",
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = main(["qc", str(root), "--max-cps", "15.0"])
            self.assertEqual(rc, 1)
            self.assertIn("QC FAIL", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
