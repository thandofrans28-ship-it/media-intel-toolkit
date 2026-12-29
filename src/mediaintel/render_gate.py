"""Automated Render & Delivery QA Gate for media-intel-toolkit.

Validates rendered audio/subtitle delivery packages against configurable
broadcast & YouTube Shorts quality specifications before publication:
- Non-empty audio asset within target duration tolerance
- Peak dBFS ceiling (e.g. <= -1.0 dBFS true-peak headroom) and zero clipped samples
- Optional SRT subtitle verification (non-empty cues, zero overlaps, max CPS)
Returns a structured JSON-serializable QA certificate with explicit failure reasons.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from mediaintel.qc import analyze_wav_qc
from mediaintel.subtitles import parse_srt, validate_subtitles


@dataclass(frozen=True)
class DeliverySpec:
    min_duration_s: float = 0.5
    max_duration_s: float = 3600.0
    max_peak_dbfs: float = -0.5
    allow_clipping: bool = False
    max_cps_limit: float = 22.0
    require_subtitles: bool = False


@dataclass(frozen=True)
class RenderGateResult:
    passed: bool
    wav_path: str
    srt_path: str | None
    duration_s: float
    peak_dbfs: float
    clipped_samples: int
    subtitle_cues: int
    failures: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def evaluate_render_gate(
    wav_path: Path | str,
    srt_path: Path | str | None = None,
    spec: DeliverySpec = DeliverySpec(),
) -> RenderGateResult:
    """Evaluate a rendered WAV (+ optional SRT) against a DeliverySpec."""
    w_path = Path(wav_path)
    failures: list[str] = []

    if not w_path.exists() or w_path.stat().st_size == 0:
        return RenderGateResult(
            passed=False,
            wav_path=str(w_path),
            srt_path=str(srt_path) if srt_path else None,
            duration_s=0.0,
            peak_dbfs=-float("inf"),
            clipped_samples=0,
            subtitle_cues=0,
            failures=[f"Audio file missing or empty: {w_path}"],
        )

    rep = analyze_wav_qc(w_path)
    if rep.duration_s < spec.min_duration_s:
        failures.append(f"Duration {rep.duration_s:.2f}s below minimum {spec.min_duration_s:.2f}s")
    if rep.duration_s > spec.max_duration_s:
        failures.append(f"Duration {rep.duration_s:.2f}s exceeds maximum {spec.max_duration_s:.2f}s")
    if rep.peak_dbfs > spec.max_peak_dbfs:
        failures.append(f"Peak {rep.peak_dbfs:.2f} dBFS exceeds ceiling {spec.max_peak_dbfs:.2f} dBFS")
    if not spec.allow_clipping and rep.clipped_samples > 0:
        failures.append(f"Detected {rep.clipped_samples} clipped sample(s)")

    sub_cues = 0
    if srt_path is not None:
        s_path = Path(srt_path)
        if not s_path.exists():
            failures.append(f"Subtitle file missing: {s_path}")
        else:
            cues = parse_srt(s_path.read_text(encoding="utf-8", errors="replace"))
            sub_cues = len(cues)
            qc = validate_subtitles(cues, max_cps_limit=spec.max_cps_limit)
            if qc.cue_count == 0:
                failures.append("Subtitle file contains 0 cues")
            if qc.overlaps:
                failures.append(f"Subtitle contains {len(qc.overlaps)} overlapping cue(s)")
            if qc.max_cps > spec.max_cps_limit:
                failures.append(f"Subtitle max CPS {qc.max_cps:.1f} exceeds {spec.max_cps_limit:.1f}")
    elif spec.require_subtitles:
        failures.append("Subtitles required by DeliverySpec but none provided")

    return RenderGateResult(
        passed=len(failures) == 0,
        wav_path=str(w_path),
        srt_path=str(srt_path) if srt_path else None,
        duration_s=rep.duration_s,
        peak_dbfs=rep.peak_dbfs,
        clipped_samples=rep.clipped_samples,
        subtitle_cues=sub_cues,
        failures=failures,
    )
