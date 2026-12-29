"""Pure-Python 16-bit PCM WAV Loudness Normalization & Safe Headroom Limiter.

Computes RMS dBFS, estimates gain required to reach a target loudness level
(e.g. -14.0 dBFS RMS proxy for YouTube/podcast voiceovers), caps gain to preserve
a configurable peak ceiling (e.g. -1.0 dBFS) so zero samples clip, and optionally
writes the normalized 16-bit PCM WAV output.
"""

from __future__ import annotations

import math
import struct
import wave
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class LoudnessPlan:
    input_rms_dbfs: float
    input_peak_dbfs: float
    target_rms_dbfs: float
    max_peak_dbfs: float
    applied_gain_db: float
    output_peak_dbfs: float
    limited_by_headroom: bool


def _read_pcm16(path: Path) -> tuple[wave._wave_params, list[int]]:
    with wave.open(str(path), "rb") as wf:
        params = wf.getparams()
        if params.sampwidth != 2:
            raise ValueError("Only 16-bit PCM WAV files are supported")
        raw = wf.readframes(params.nframes)
    n = len(raw) // 2
    samples = list(struct.unpack(f"<{n}h", raw)) if n else []
    return params, samples


def plan_wav_normalization(
    path: Path | str,
    target_rms_dbfs: float = -16.0,
    max_peak_dbfs: float = -1.0,
) -> LoudnessPlan:
    """Calculate peak-safe normalization gain for a 16-bit PCM WAV file."""
    _, samples = _read_pcm16(Path(path))
    if not samples:
        return LoudnessPlan(-float("inf"), -float("inf"), target_rms_dbfs, max_peak_dbfs, 0.0, -float("inf"), False)

    peak = max(abs(s) for s in samples)
    if peak == 0:
        return LoudnessPlan(-float("inf"), -float("inf"), target_rms_dbfs, max_peak_dbfs, 0.0, -float("inf"), False)

    rms = math.sqrt(sum(s * s for s in samples) / len(samples))
    rms_db = 20.0 * math.log10(rms / 32768.0)
    peak_db = 20.0 * math.log10(peak / 32768.0)

    desired_gain = target_rms_dbfs - rms_db
    max_safe_gain = max_peak_dbfs - peak_db
    limited = desired_gain > max_safe_gain
    applied = min(desired_gain, max_safe_gain)
    out_peak = peak_db + applied

    return LoudnessPlan(
        input_rms_dbfs=rms_db,
        input_peak_dbfs=peak_db,
        target_rms_dbfs=target_rms_dbfs,
        max_peak_dbfs=max_peak_dbfs,
        applied_gain_db=applied,
        output_peak_dbfs=out_peak,
        limited_by_headroom=limited,
    )


def normalize_wav_file(
    src: Path | str,
    dst: Path | str,
    target_rms_dbfs: float = -16.0,
    max_peak_dbfs: float = -1.0,
) -> LoudnessPlan:
    """Normalize a 16-bit PCM WAV file to target_rms_dbfs without exceeding max_peak_dbfs."""
    src_p = Path(src)
    dst_p = Path(dst)
    params, samples = _read_pcm16(src_p)
    plan = plan_wav_normalization(src_p, target_rms_dbfs=target_rms_dbfs, max_peak_dbfs=max_peak_dbfs)
    lin_gain = 10.0 ** (plan.applied_gain_db / 20.0) if math.isfinite(plan.applied_gain_db) else 1.0

    scaled = [max(-32768, min(32767, int(round(s * lin_gain)))) for s in samples]
    dst_p.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(dst_p), "wb") as wf:
        wf.setparams(params)
        wf.writeframes(struct.pack(f"<{len(scaled)}h", *scaled))
    return plan
