"""Unit tests for media bitrate & PCM WAV storage budget estimator."""

from __future__ import annotations

import unittest

from mediaintel.storage_estimator import (
    estimate_encoded_storage,
    estimate_pcm_wav_bytes,
)


class TestStorageEstimator(unittest.TestCase):
    def test_encoded_video_storage_budget(self) -> None:
        # 8000 kbps total for 8 seconds = 8,000,000 bytes (zero overhead)
        b = estimate_encoded_storage(8.0, video_kbps=7808.0, audio_kbps=192.0, container_overhead_pct=0.0)
        self.assertEqual(b.size_bytes, 8_000_000)
        self.assertAlmostEqual(b.size_mb, 8_000_000 / (1024.0 ** 2), places=6)

    def test_uncompressed_pcm_wav_exact_byte_size(self) -> None:
        # 1.0 s @ 48 kHz, stereo, 16-bit = 48000 * 2 * 2 + 44 = 192,044 bytes
        self.assertEqual(estimate_pcm_wav_bytes(1.0, 48000, 2, 16), 192_044)


if __name__ == "__main__":
    unittest.main()
