# Tutorial: Low-RAM WAV Audio QC & SRT/WebVTT Subtitle Validation

`media-intel-toolkit` includes zero-dependency, low-RAM (<8 GB laptop friendly) quality-control modules for automated audio and captioning pipelines.

## 1. Analyze 16-Bit PCM WAV Peak/RMS dBFS, Clipping & Silence

```python
from mediaintel.qc import analyze_wav_qc

report = analyze_wav_qc("path/to/voiceover.wav", silence_threshold_dbfs=-45.0, min_silence_s=0.3)
print(f"Duration: {report.duration_s}s | Peak: {report.peak_dbfs} dBFS | RMS: {report.rms_dbfs} dBFS")
print(f"Clipped samples: {report.clipped_samples} | Passed: {report.passed_no_clipping}")
print(f"Silence intervals: {len(report.silence_intervals)}")
```

## 2. Render, Parse & QC-Validate SRT and WebVTT Subtitles

```python
from mediaintel.subtitles import SubtitleCue, parse_srt, render_srt, render_vtt, validate_subtitles

cues = [
    SubtitleCue(1, 0.0, 2.5, "Welcome to South African power systems."),
    SubtitleCue(2, 2.6, 5.1, "Grid frequency is 50 Hz."),
]
srt_text = render_srt(cues)
vtt_text = render_vtt(cues)
qc = validate_subtitles(parse_srt(srt_text), max_cps_limit=22.0)
print("Subtitle QC passed:", qc.passed, "| Max CPS:", qc.max_cps)
```
