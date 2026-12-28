"""Unit tests for mediaintel.qc audio quality verification & silence detection."""

from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

from mediaintel.qc import analyze_wav_qc


def _write_pcm16_wav(path: Path, samples: list[int], sr: int = 16000) -> None:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))


def test_clean_sine_wave_passes_qc_no_clipping(tmp_path: Path) -> None:
    sr = 16000
    # 0.5s clean 440 Hz tone at -6 dBFS (~0.5 amplitude)
    samples = [int(0.5 * 32767 * math.sin(2 * math.pi * 440 * i / sr)) for i in range(sr // 2)]
    wav_file = tmp_path / "clean.wav"
    _write_pcm16_wav(wav_file, samples, sr=sr)

    report = analyze_wav_qc(wav_file)
    assert report.passed_no_clipping is True
    assert report.clipped_samples == 0
    assert -6.5 <= report.peak_dbfs <= -5.5
    assert report.silence_intervals == []


def test_clipped_and_silent_audio_detected(tmp_path: Path) -> None:
    sr = 16000
    # 0.2s clipped full-scale + 0.5s silence + 0.2s tone
    clipped_seg = [32767] * int(0.2 * sr)
    silent_seg = [0] * int(0.5 * sr)
    tone_seg = [int(0.4 * 32767 * math.sin(2 * math.pi * 440 * i / sr)) for i in range(int(0.2 * sr))]
    wav_file = tmp_path / "clipped_silent.wav"
    _write_pcm16_wav(wav_file, clipped_seg + silent_seg + tone_seg, sr=sr)

    report = analyze_wav_qc(wav_file, min_silence_s=0.3)
    assert report.passed_no_clipping is False
    assert report.clipped_samples == len(clipped_seg)
    assert len(report.silence_intervals) == 1
    assert report.silence_intervals[0].duration_s >= 0.45
