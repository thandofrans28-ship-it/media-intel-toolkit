"""Reproducible ASR Transcription Evaluation: Word Error Rate (WER) & Character Error Rate (CER).

Pure-Python Levenshtein dynamic-programming alignment for evaluating faster-whisper
or other speech-to-text transcripts against ground-truth reference transcripts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_PUNCT_RE = re.compile(r"[^\w\s']", flags=re.UNICODE)


@dataclass(frozen=True)
class EditCounts:
    substitutions: int
    deletions: int
    insertions: int
    reference_length: int
    error_rate: float


def normalize_transcript(text: str) -> str:
    """Lowercase, strip punctuation, and collapse whitespace for reproducible ASR scoring."""
    cleaned = _PUNCT_RE.sub(" ", text.lower())
    return " ".join(cleaned.split())


def _levenshtein_counts(ref: list[str], hyp: list[str]) -> EditCounts:
    n = len(ref)
    m = len(hyp)
    # dp[i][j] = (total_edits, subs, dels, ins)
    dp = [[(0, 0, 0, 0)] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        dp[i][0] = (i, 0, i, 0)
    for j in range(1, m + 1):
        dp[0][j] = (j, 0, 0, j)

    for i in range(1, n + 1):
        r_tok = ref[i - 1]
        for j in range(1, m + 1):
            if r_tok == hyp[j - 1]:
                dp[i][j] = dp[i - 1][j - 1]
            else:
                s_c, s_s, s_d, s_i = dp[i - 1][j - 1]
                d_c, d_s, d_d, d_i = dp[i - 1][j]
                i_c, i_s, i_d, i_i = dp[i][j - 1]
                best = min(
                    (s_c + 1, s_s + 1, s_d, s_i),
                    (d_c + 1, d_s, d_d + 1, d_i),
                    (i_c + 1, i_s, i_d, i_i + 1),
                    key=lambda t: t[0],
                )
                dp[i][j] = best

    tot, subs, dels, ins = dp[n][m]
    rate = (tot / n) if n > 0 else (0.0 if m == 0 else 1.0)
    return EditCounts(
        substitutions=subs,
        deletions=dels,
        insertions=ins,
        reference_length=n,
        error_rate=rate,
    )


def compute_wer(reference: str, hypothesis: str, *, normalize: bool = True) -> EditCounts:
    """Compute Word Error Rate (WER = (S + D + I) / N_ref)."""
    r_str = normalize_transcript(reference) if normalize else reference
    h_str = normalize_transcript(hypothesis) if normalize else hypothesis
    return _levenshtein_counts(r_str.split(), h_str.split())


def compute_cer(reference: str, hypothesis: str, *, normalize: bool = True) -> EditCounts:
    """Compute Character Error Rate (CER = (S + D + I) / N_chars_ref)."""
    r_str = normalize_transcript(reference) if normalize else reference
    h_str = normalize_transcript(hypothesis) if normalize else hypothesis
    return _levenshtein_counts(list(r_str), list(h_str))
