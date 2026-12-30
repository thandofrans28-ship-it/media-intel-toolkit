"""Reproducible CPU-only benchmark suite for media-intel-toolkit.

Synthesizes deterministic 16-bit PCM WAV fixtures and timestamped subtitle
corpora in an isolated temporary directory (zero private media required), runs
a warmup pass followed by ``--iterations`` timed runs with ``tracemalloc``, and
reports median/p95 latency, throughput, and peak Python heap allocation for 10
core media-engineering kernels.

Usage:
    python scripts/run_benchmarks.py --iterations 7 --json-out benchmarks_cpu.json
"""

from __future__ import annotations

import argparse
import json
import math
import platform
import statistics
import struct
import sys
import tempfile
import time
import tracemalloc
import wave
from pathlib import Path
from typing import Any, Callable

# Allow direct execution without an editable install
_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from mediaintel.dedupe import cosine_similarity, wav_energy_fingerprint
from mediaintel.loudness import normalize_wav_file, plan_wav_normalization
from mediaintel.qc import analyze_wav_qc
from mediaintel.render_gate import DeliverySpec, evaluate_render_gate
from mediaintel.speech_metrics import compute_cer, compute_wer
from mediaintel.storage_estimator import estimate_encoded_storage, estimate_pcm_wav_bytes
from mediaintel.subtitle_sync import cues_to_webvtt, rescale_cues
from mediaintel.subtitles import SubtitleCue, parse_srt, render_srt, validate_subtitles
from mediaintel.timeline_export import TimelineMarker, export_audacity_labels, export_cmx3600_edl
from mediaintel.transcript_index import TranscriptIndex


def _write_synthetic_wav(path: Path, duration_s: float = 10.0, sample_rate: int = 16_000) -> Path:
    """Write a deterministic 16-bit mono PCM WAV with speech-like tone bursts and pauses."""
    n_samples = int(duration_s * sample_rate)
    samples = bytearray(n_samples * 2)
    amp = 0.28 * 32767.0  # ~ -11 dBFS peak (headroom-safe, non-clipping)
    for i in range(n_samples):
        t = i / sample_rate
        # Alternate 1.5s tone burst + 0.5s silence so silence detector finds real pauses
        if (t % 2.0) < 1.5:
            val = int(amp * (0.7 * math.sin(2.0 * math.pi * 440.0 * t) + 0.3 * math.sin(2.0 * math.pi * 880.0 * t)))
        else:
            val = 0
        struct.pack_into("<h", samples, i * 2, val)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(samples))
    return path


def _make_cues(count: int) -> list[SubtitleCue]:
    vocab = [
        "renewable", "grid", "inverter", "voltage", "microgrid", "battery",
        "frequency", "substation", "solar", "dispatch", "reliability", "South",
        "Africa", "power", "harmonic", "transformer", "storage", "caption",
    ]
    cues: list[SubtitleCue] = []
    for i in range(count):
        start = i * 2.5
        end = start + 2.2
        words = [vocab[(i * 3 + k) % len(vocab)] for k in range(6)]
        cues.append(SubtitleCue(index=i + 1, start_s=start, end_s=end, text=" ".join(words)))
    return cues


def _measure(
    name: str,
    unit: str,
    work_units: float,
    fn: Callable[[], Any],
    iterations: int,
) -> dict[str, Any]:
    # Warmup run
    fn()
    times_ms: list[float] = []
    peak_kib_max = 0.0
    for _ in range(iterations):
        tracemalloc.start()
        t0 = time.perf_counter()
        fn()
        dt_ms = (time.perf_counter() - t0) * 1000.0
        _, peak_bytes = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        times_ms.append(dt_ms)
        peak_kib_max = max(peak_kib_max, peak_bytes / 1024.0)

    times_sorted = sorted(times_ms)
    median_ms = statistics.median(times_sorted)
    p95_idx = min(len(times_sorted) - 1, int(math.ceil(0.95 * len(times_sorted))) - 1)
    p95_ms = times_sorted[p95_idx]
    throughput = work_units / (median_ms / 1000.0) if median_ms > 0 else 0.0
    return {
        "benchmark": name,
        "iterations": iterations,
        "work_units": work_units,
        "unit": unit,
        "median_ms": round(median_ms, 3),
        "p95_ms": round(p95_ms, 3),
        "min_ms": round(times_sorted[0], 3),
        "throughput_per_s": round(throughput, 2),
        "peak_heap_kib": round(peak_kib_max, 2),
    }


def run_all_benchmarks(iterations: int = 7, wav_duration_s: float = 2.0) -> dict[str, Any]:
    """Execute all 10 deterministic CPU-only media-intel-toolkit benchmarks."""
    if iterations < 1:
        raise ValueError("iterations must be >= 1")

    with tempfile.TemporaryDirectory(prefix="mediaintel_bench_") as tmp:
        tmp_dir = Path(tmp)
        wav_path = _write_synthetic_wav(tmp_dir / "fixture.wav", duration_s=wav_duration_s)
        norm_out = tmp_dir / "fixture_norm.wav"
        cues_500 = _make_cues(500)
        cues_1000 = _make_cues(1000)
        srt_text = render_srt(cues_500)
        srt_path = tmp_dir / "fixture.srt"
        srt_path.write_text(srt_text, encoding="utf-8")

        ref_text = " ".join(c.text for c in cues_500[:15])
        hyp_text = ref_text.replace("voltage", "voltages", 3).replace("battery", "storage", 2)
        markers_200 = [
            TimelineMarker(start_s=i * 3.0, end_s=i * 3.0 + 2.5, label=f"Scene {i + 1:03d}")
            for i in range(200)
        ]

        # Pre-index for isolated search benchmark
        search_idx = TranscriptIndex(":memory:")
        search_idx.index_cues("bench_vid", cues_1000)
        queries = ["solar AND microgrid", "voltage", "battery OR storage", "transformer", "inverter"] * 10

        results: list[dict[str, Any]] = []
        results.append(
            _measure(
                "wav_qc_analysis",
                "audio_s",
                wav_duration_s,
                lambda: analyze_wav_qc(wav_path),
                iterations,
            )
        )
        results.append(
            _measure(
                "wav_loudness_normalize",
                "audio_s",
                wav_duration_s,
                lambda: (
                    plan_wav_normalization(wav_path, target_rms_dbfs=-16.0, max_peak_dbfs=-1.0),
                    normalize_wav_file(wav_path, norm_out, target_rms_dbfs=-16.0, max_peak_dbfs=-1.0),
                ),
                iterations,
            )
        )
        results.append(
            _measure(
                "wav_acoustic_fingerprint",
                "audio_s",
                wav_duration_s,
                lambda: cosine_similarity(
                    wav_energy_fingerprint(wav_path, bins=64),
                    wav_energy_fingerprint(wav_path, bins=64),
                ),
                iterations,
            )
        )
        results.append(
            _measure(
                "subtitle_srt_roundtrip_qc",
                "cues",
                500.0,
                lambda: validate_subtitles(parse_srt(render_srt(cues_500))),
                iterations,
            )
        )
        results.append(
            _measure(
                "subtitle_sync_webvtt",
                "cues",
                500.0,
                lambda: cues_to_webvtt(rescale_cues(cues_500, offset_s=0.125, scale=1.001)),
                iterations,
            )
        )
        results.append(
            _measure(
                "speech_wer_cer_eval",
                "words",
                float(len(ref_text.split())),
                lambda: (compute_wer(ref_text, hyp_text), compute_cer(ref_text, hyp_text)),
                iterations,
            )
        )

        def _index_once() -> int:
            idx = TranscriptIndex(":memory:")
            try:
                return idx.index_cues("bench_vid", cues_1000)
            finally:
                idx.close()

        results.append(
            _measure("transcript_fts5_index", "cues", 1000.0, _index_once, iterations)
        )
        results.append(
            _measure(
                "transcript_fts5_search",
                "queries",
                float(len(queries)),
                lambda: [search_idx.search(q, limit=10) for q in queries],
                iterations,
            )
        )
        results.append(
            _measure(
                "timeline_edl_audacity_export",
                "markers",
                200.0,
                lambda: (
                    export_cmx3600_edl(markers_200, title="BENCH_SEQ", fps=24),
                    export_audacity_labels(markers_200),
                ),
                iterations,
            )
        )
        results.append(
            _measure(
                "render_gate_and_storage_budget",
                "deliverables",
                1.0,
                lambda: (
                    evaluate_render_gate(wav_path, srt_path, DeliverySpec(require_subtitles=True)),
                    estimate_encoded_storage(3600.0, video_kbps=4500.0, audio_kbps=192.0),
                    estimate_pcm_wav_bytes(3600.0, sample_rate_hz=48_000, channels=2, bit_depth=24),
                ),
                iterations,
            )
        )
        search_idx.close()

    return {
        "suite": "media-intel-toolkit-cpu-benchmarks",
        "python": platform.python_version(),
        "platform": platform.platform(),
        "processor": platform.processor() or platform.machine(),
        "iterations": iterations,
        "wav_duration_s": wav_duration_s,
        "benchmark_count": len(results),
        "results": results,
    }


def format_markdown(report: dict[str, Any]) -> str:
    lines = [
        f"CPU benchmark suite (`Python {report['python']}`, `{report['platform']}`, `iterations={report['iterations']}`):",
        "",
        "| Benchmark | Work | Median (ms) | p95 (ms) | Throughput (/s) | Peak heap (KiB) |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for r in report["results"]:
        lines.append(
            f"| `{r['benchmark']}` | {r['work_units']:g} {r['unit']} | "
            f"{r['median_ms']:.3f} | {r['p95_ms']:.3f} | {r['throughput_per_s']:,.1f} | {r['peak_heap_kib']:.1f} |"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run reproducible CPU-only media-intel-toolkit benchmarks.")
    parser.add_argument("--iterations", type=int, default=7, help="Measured iterations per benchmark (default: 7)")
    parser.add_argument("--wav-duration-s", type=float, default=2.0, help="Synthetic WAV length in seconds (default: 2)")
    parser.add_argument("--json-out", type=Path, default=None, help="Optional path to write raw JSON evidence")
    args = parser.parse_args(argv)

    report = run_all_benchmarks(iterations=args.iterations, wav_duration_s=args.wav_duration_s)
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(format_markdown(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
