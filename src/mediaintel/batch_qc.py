"""Batch Audio & Subtitle Quality-Control Runner for media-intel-toolkit."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mediaintel.qc import analyze_wav_qc
from mediaintel.subtitles import parse_srt, validate_subtitles


def run_batch_qc(directory: Path | str, *, max_cps_limit: float = 22.0) -> dict[str, Any]:
    """Scan a directory of .wav and .srt assets and return a structured QC report."""
    root = Path(directory)
    wav_reports: list[dict[str, Any]] = []
    srt_reports: list[dict[str, Any]] = []

    for wav_file in sorted(root.glob("*.wav")):
        rep = analyze_wav_qc(wav_file)
        wav_reports.append({
            "file": wav_file.name,
            "duration_s": rep.duration_s,
            "peak_dbfs": rep.peak_dbfs,
            "clipped_samples": rep.clipped_samples,
            "passed": rep.passed_no_clipping,
        })

    for srt_file in sorted(root.glob("*.srt")):
        cues = parse_srt(srt_file.read_text(encoding="utf-8", errors="replace"))
        qc = validate_subtitles(cues, max_cps_limit=max_cps_limit)
        srt_reports.append({
            "file": srt_file.name,
            "cue_count": qc.cue_count,
            "overlaps": len(qc.overlaps),
            "max_cps": qc.max_cps,
            "passed": qc.passed,
        })

    all_passed = all(r["passed"] for r in wav_reports) and all(r["passed"] for r in srt_reports)
    return {
        "directory": str(root),
        "wav_count": len(wav_reports),
        "srt_count": len(srt_reports),
        "all_passed": all_passed,
        "wav_reports": wav_reports,
        "srt_reports": srt_reports,
    }
