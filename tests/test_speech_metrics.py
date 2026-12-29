"""Unit tests for reproducible ASR WER & CER transcription evaluation."""

from __future__ import annotations

import unittest

from mediaintel.speech_metrics import compute_cer, compute_wer


class TestSpeechMetrics(unittest.TestCase):
    def test_exact_match_after_punctuation_normalization_gives_zero_wer(self) -> None:
        res = compute_wer("Hello, World! This is 50 Hz.", "hello world this is 50 hz")
        self.assertEqual(res.error_rate, 0.0)
        self.assertEqual(res.substitutions, 0)
        self.assertEqual(res.deletions, 0)
        self.assertEqual(res.insertions, 0)

    def test_known_substitution_deletion_insertion_wer_and_cer(self) -> None:
        # Ref (4 words): "the cat sat down" -> Hyp: "the dog sat quickly down"
        # 1 sub (cat->dog) + 1 ins (quickly) = 2 / 4 = 0.50
        wer = compute_wer("the cat sat down", "the dog sat quickly down")
        self.assertEqual(wer.reference_length, 4)
        self.assertEqual(wer.substitutions, 1)
        self.assertEqual(wer.insertions, 1)
        self.assertEqual(wer.deletions, 0)
        self.assertAlmostEqual(wer.error_rate, 0.5, places=6)

        cer = compute_cer("abcde", "abxde")
        self.assertAlmostEqual(cer.error_rate, 0.2, places=6)


if __name__ == "__main__":
    unittest.main()
