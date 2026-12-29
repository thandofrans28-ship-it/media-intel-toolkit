"""Media Bitrate, Uncompressed PCM WAV & Production Storage Budget Estimator."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class StorageBudget:
    duration_s: float
    total_kbps: float
    size_bytes: int
    size_mb: float
    size_gb: float


def estimate_encoded_storage(
    duration_s: float,
    video_kbps: float,
    audio_kbps: float = 192.0,
    container_overhead_pct: float = 2.0,
) -> StorageBudget:
    """Estimate encoded MP4/MKV file size from video + audio bitrates."""
    if duration_s < 0 or video_kbps < 0 or audio_kbps < 0 or container_overhead_pct < 0:
        raise ValueError("Duration, bitrates, and overhead must be non-negative")
    total_kbps = video_kbps + audio_kbps
    raw_bytes = (total_kbps * 1000.0 / 8.0) * duration_s
    total_bytes = int(round(raw_bytes * (1.0 + container_overhead_pct / 100.0)))
    return StorageBudget(
        duration_s=duration_s,
        total_kbps=total_kbps,
        size_bytes=total_bytes,
        size_mb=total_bytes / (1024.0 ** 2),
        size_gb=total_bytes / (1024.0 ** 3),
    )


def estimate_pcm_wav_bytes(
    duration_s: float,
    sample_rate_hz: int = 48000,
    channels: int = 2,
    bit_depth: int = 16,
) -> int:
    """Exact uncompressed PCM WAV file size (44-byte RIFF header + raw sample payload)."""
    if duration_s < 0 or sample_rate_hz <= 0 or channels <= 0 or bit_depth not in (8, 16, 24, 32):
        raise ValueError("Invalid PCM WAV parameters")
    payload = int(round(duration_s * sample_rate_hz)) * channels * (bit_depth // 8)
    return 44 + payload
