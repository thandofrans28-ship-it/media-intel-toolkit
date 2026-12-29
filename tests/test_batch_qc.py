"""Unit tests for mediaintel.batch_qc directory WAV + SRT quality-control runner."""

from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

from mediaintel.batch_qc import run_batch_qc
from mediaintel.subtitles import SubtitleCue, render_srt


def test_batch_qc_passes_clean_directory(tmp_path: Path) -> None:
    sr = 16000
    samples = [int(0.4 * 32767 * math.sin(2 * math.pi * 440 * i / sr)) for i in range(sr // 4)]
    wav_p = tmp_path / "sample.wav"
    with wave.open(str(wav_p), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))

    srt_p = tmp_path / "sample.srt"
    srt_p.write_text(render_srt([SubtitleCue(1, 0.0, 2.5, "Clean audio test.")]), encoding="utf-8")

    summary = run_batch_qc(tmp_path)
    assert summary["wav_count"] == 1
    assert summary["srt_count"] == 1
    assert summary["all_passed"] is True
