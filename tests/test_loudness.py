"""Unit tests for pure-Python WAV loudness normalization & peak headroom limiting."""

from __future__ import annotations

import math
import struct
import tempfile
import unittest
import wave
from pathlib import Path

from mediaintel.loudness import normalize_wav_file, plan_wav_normalization
from mediaintel.qc import analyze_wav_qc


def _write_tone(path: Path, amp: float, sr: int = 8000, dur_s: float = 0.5) -> None:
    n = int(sr * dur_s)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        samples = [int(round(amp * 32767 * math.sin(2.0 * math.pi * 440.0 * i / sr))) for i in range(n)]
        wf.writeframes(struct.pack(f"<{n}h", *samples))


class TestLoudness(unittest.TestCase):
    def test_quiet_wav_normalizes_to_target_rms_without_clipping(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "quiet.wav"
            dst = root / "norm.wav"
            _write_tone(src, amp=0.05)  # ~ -29 dBFS RMS
            plan = normalize_wav_file(src, dst, target_rms_dbfs=-16.0, max_peak_dbfs=-1.0)
            self.assertFalse(plan.limited_by_headroom)
            self.assertGreater(plan.applied_gain_db, 10.0)
            qc = analyze_wav_qc(dst)
            self.assertEqual(qc.clipped_samples, 0)
            self.assertAlmostEqual(qc.rms_dbfs, -16.0, delta=0.25)

    def test_high_crest_signal_respects_peak_headroom_ceiling(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "hot_target.wav"
            _write_tone(src, amp=0.5)  # peak ~ -6 dBFS, rms ~ -9 dBFS
            plan = plan_wav_normalization(src, target_rms_dbfs=-2.0, max_peak_dbfs=-1.0)
            self.assertTrue(plan.limited_by_headroom)
            self.assertAlmostEqual(plan.output_peak_dbfs, -1.0, places=3)


if __name__ == "__main__":
    unittest.main()
