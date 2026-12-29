"""Unit tests for media asset exact deduplication & acoustic fingerprinting."""

from __future__ import annotations

import math
import struct
import tempfile
import unittest
import wave
from pathlib import Path

from mediaintel.dedupe import (
    cosine_similarity,
    find_exact_duplicates,
    wav_energy_fingerprint,
)


def _write_envelope_wav(path: Path, amp_fn, sample_rate: int = 8000, duration_s: float = 0.5) -> None:
    n = int(sample_rate * duration_s)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        buf = bytearray()
        for i in range(n):
            t = i / sample_rate
            a = amp_fn(t)
            v = int(max(-32768, min(32767, round(a * 32767 * math.sin(2.0 * math.pi * 440.0 * t)))))
            buf.extend(struct.pack("<h", v))
        wf.writeframes(bytes(buf))


class TestDedupe(unittest.TestCase):
    def test_find_exact_duplicates_reports_group_and_reclaimable_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            payload = "1\n00:00:00,000 --> 00:00:01,000\nHello world\n"
            (root / "a.srt").write_text(payload, encoding="utf-8")
            (root / "b.srt").write_text(payload, encoding="utf-8")
            (root / "c.srt").write_text("different subtitle content", encoding="utf-8")
            groups, reclaimable = find_exact_duplicates(root)
            self.assertEqual(len(groups), 1)
            self.assertEqual(len(groups[0].paths), 2)
            self.assertEqual(reclaimable, (root / "a.srt").stat().st_size)

    def test_acoustic_fingerprint_is_gain_invariant_and_separates_shapes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # Same rising-envelope audio at 0.8x and 0.3x gain
            _write_envelope_wav(root / "loud.wav", lambda t: 0.8 * (t / 0.5))
            _write_envelope_wav(root / "quiet.wav", lambda t: 0.3 * (t / 0.5))
            # Opposite falling-envelope audio
            _write_envelope_wav(root / "falling.wav", lambda t: 0.8 * (1.0 - t / 0.5))

            fp_loud = wav_energy_fingerprint(root / "loud.wav", bins=16)
            fp_quiet = wav_energy_fingerprint(root / "quiet.wav", bins=16)
            fp_fall = wav_energy_fingerprint(root / "falling.wav", bins=16)

            self.assertGreater(cosine_similarity(fp_loud, fp_quiet), 0.999)
            self.assertLess(cosine_similarity(fp_loud, fp_fall), 0.65)


if __name__ == "__main__":
    unittest.main()
