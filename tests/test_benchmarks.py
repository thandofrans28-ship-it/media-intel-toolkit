"""Smoke tests for the reproducible CPU-only benchmark suite."""

from __future__ import annotations

import importlib.util
from pathlib import Path


def _load_bench_module():
    script_path = Path(__file__).resolve().parents[1] / "scripts" / "run_benchmarks.py"
    spec = importlib.util.spec_from_file_location("run_benchmarks", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_run_all_benchmarks_produces_valid_schema() -> None:
    mod = _load_bench_module()
    report = mod.run_all_benchmarks(iterations=2, wav_duration_s=1.0)
    assert report["benchmark_count"] == 10
    assert len(report["results"]) == 10
    names = {r["benchmark"] for r in report["results"]}
    assert "wav_qc_analysis" in names
    assert "transcript_fts5_search" in names
    assert "render_gate_and_storage_budget" in names
    for row in report["results"]:
        assert row["median_ms"] >= 0.0
        assert row["p95_ms"] >= row["min_ms"]
        assert row["peak_heap_kib"] >= 0.0
    md = mod.format_markdown(report)
    assert "| Benchmark |" in md
    assert "wav_qc_analysis" in md
