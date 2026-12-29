"""Unit tests for automated Render & Delivery QA Gate."""

from __future__ import annotations

import math
import struct
import tempfile
import unittest
import wave
from pathlib import Path

from mediaintel.render_gate import DeliverySpec, evaluate_render_gate


def _make_wav(path: Path, amp: float, duration_s: float = 1.0, sr: int = 8000) -> None:
    n = int(sr * duration_s)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        buf = bytearray()
        for i in range(n):
            v = int(max(-32768, min(32767, round(amp * 32767 * math.sin(2.0 * math.pi * 440.0 * i / sr)))))
            buf.extend(struct.pack("<h", v))
        wf.writeframes(bytes(buf))


class TestRenderGate(unittest.TestCase):
    def test_compliant_wav_and_srt_passes_gate(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            wav_p = root / "master.wav"
            srt_p = root / "master.srt"
            _make_wav(wav_p, amp=0.5, duration_s=1.0)  # ~ -6 dBFS
            srt_p.write_text("1\n00:00:00,000 --> 00:00:01,000\nClean render.\n", encoding="utf-8")

            res = evaluate_render_gate(wav_p, srt_p, DeliverySpec(max_peak_dbfs=-1.0, require_subtitles=True))
            self.assertTrue(res.passed, msg=res.failures)
            self.assertEqual(res.subtitle_cues, 1)
            self.assertEqual(res.clipped_samples, 0)

    def test_clipped_audio_and_missing_required_subtitles_fail_gate(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            wav_p = root / "hot.wav"
            _make_wav(wav_p, amp=1.2, duration_s=0.6)  # clipped at 32767
            res = evaluate_render_gate(wav_p, None, DeliverySpec(max_peak_dbfs=-1.0, require_subtitles=True))
            self.assertFalse(res.passed)
            self.assertGreaterEqual(len(res.failures), 2)


if __name__ == "__main__":
    unittest.main()
