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
    # Two-row O(m) DP: row[j] = (total_edits, subs, dels, ins)
    prev = [(j, 0, 0, j) for j in range(m + 1)]
    for i in range(1, n + 1):
        r_tok = ref[i - 1]
        curr: list[tuple[int, int, int, int]] = [(i, 0, i, 0)] * (m + 1)
        left = curr[0]
        for j in range(1, m + 1):
            if r_tok == hyp[j - 1]:
                cell = prev[j - 1]
            else:
                s_c, s_s, s_d, s_i = prev[j - 1]
                d_c, d_s, d_d, d_i = prev[j]
                i_c, i_s, i_d, i_i = left
                # Preserve tie-break priority: substitution <= deletion <= insertion
                if s_c <= d_c and s_c <= i_c:
                    cell = (s_c + 1, s_s + 1, s_d, s_i)
                elif d_c <= i_c:
                    cell = (d_c + 1, d_s, d_d + 1, d_i)
                else:
                    cell = (i_c + 1, i_s, i_d, i_i + 1)
            curr[j] = cell
            left = cell
        prev = curr

    tot, subs, dels, ins = prev[m]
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
