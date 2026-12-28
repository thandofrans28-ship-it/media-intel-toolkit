"""Zero-dependency, low-RAM PCM/WAV audio quality verification and silence detection.

Designed for automated media pipelines (AudioForge, animation studio, voiceover QC)
on constrained hardware (<8 GB RAM) without requiring private media assets.
"""

from __future__ import annotations

import math
import struct
import wave
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class SilenceInterval:
    start_s: float
    end_s: float
    duration_s: float


@dataclass(frozen=True)
class AudioQCReport:
    path: str
    sample_rate_hz: int
    channels: int
    sample_width_bytes: int
    duration_s: float
    peak_dbfs: float
    rms_dbfs: float
    clipped_samples: int
    clipping_ratio: float
    silence_intervals: list[SilenceInterval]
    passed_no_clipping: bool


def _dbfs(linear: float) -> float:
    if linear <= 1e-12:
        return -120.0
    return round(20.0 * math.log10(linear), 3)


def analyze_wav_qc(
    wav_path: Path | str,
    *,
    silence_threshold_dbfs: float = -45.0,
    min_silence_s: float = 0.25,
    frame_ms: float = 20.0,
    clip_threshold: float = 0.999,
) -> AudioQCReport:
    """Analyze a 16-bit PCM WAV file for peak/RMS dBFS, clipping, and silence intervals."""
    p = Path(wav_path)
    if not p.exists():
        raise FileNotFoundError(f"WAV file not found: {p}")

    with wave.open(str(p), "rb") as wf:
        channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        sr = wf.getframerate()
        n_frames = wf.getnframes()
        if sampwidth != 2:
            raise ValueError(f"Only 16-bit PCM WAV is supported (got {sampwidth * 8}-bit)")
        raw = wf.readframes(n_frames)

    total_samples = n_frames * channels
    if total_samples == 0:
        return AudioQCReport(
            path=str(p),
            sample_rate_hz=sr,
            channels=channels,
            sample_width_bytes=sampwidth,
            duration_s=0.0,
            peak_dbfs=-120.0,
            rms_dbfs=-120.0,
            clipped_samples=0,
            clipping_ratio=0.0,
            silence_intervals=[],
            passed_no_clipping=True,
        )

    samples = struct.unpack(f"<{total_samples}h", raw)
    scale = 32768.0

    peak = 0.0
    sum_sq = 0.0
    clipped = 0
    for s in samples:
        norm = abs(s) / scale
        if norm > peak:
            peak = norm
        if norm >= clip_threshold:
            clipped += 1
        sum_sq += (s / scale) ** 2

    rms = math.sqrt(sum_sq / total_samples)
    duration_s = n_frames / float(sr)

    # Frame-based silence detection
    win_frames = max(1, int(round(sr * (frame_ms / 1000.0))))
    silence_lin = 10.0 ** (silence_threshold_dbfs / 20.0)
    intervals: list[SilenceInterval] = []
    in_silence = False
    sil_start = 0.0

    for f_start in range(0, n_frames, win_frames):
        f_end = min(n_frames, f_start + win_frames)
        s_lo = f_start * channels
        s_hi = f_end * channels
        chunk = samples[s_lo:s_hi]
        c_rms = math.sqrt(sum((v / scale) ** 2 for v in chunk) / max(1, len(chunk)))
        t_lo = f_start / float(sr)
        if c_rms < silence_lin:
            if not in_silence:
                in_silence = True
                sil_start = t_lo
        else:
            if in_silence:
                in_silence = False
                if t_lo - sil_start >= min_silence_s:
                    intervals.append(
                        SilenceInterval(
                            start_s=round(sil_start, 3),
                            end_s=round(t_lo, 3),
                            duration_s=round(t_lo - sil_start, 3),
                        )
                    )
    if in_silence and (duration_s - sil_start) >= min_silence_s:
        intervals.append(
            SilenceInterval(
                start_s=round(sil_start, 3),
                end_s=round(duration_s, 3),
                duration_s=round(duration_s - sil_start, 3),
            )
        )

    return AudioQCReport(
        path=str(p),
        sample_rate_hz=sr,
        channels=channels,
        sample_width_bytes=sampwidth,
        duration_s=round(duration_s, 4),
        peak_dbfs=_dbfs(peak),
        rms_dbfs=_dbfs(rms),
        clipped_samples=clipped,
        clipping_ratio=round(clipped / total_samples, 6),
        silence_intervals=intervals,
        passed_no_clipping=(clipped == 0),
    )
