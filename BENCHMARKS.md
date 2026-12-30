# Benchmarks

All figures were measured. The hardware is stated for each. Nothing is extrapolated unless marked *estimate*.

## Real library (18 Dec 2026, private data, not in this repo)

| Work | Hardware | Result |
|---|---|---|
| Deterministic stages, 79 videos (~70 min) | 4 vCPU cloud container | 239 s |
| base int8 transcription, 68 videos (3,714 s audio) | 1 vCPU, ~1 GB | 420 s (8.8x real time), peak ~409 MB |
| tiny int8, 120 s windows, 41 videos (9,607 s audio) | 1 vCPU, ~1 GB | 532 s (18.1x real time), peak 415 MB |
| base int8 on the 1 GB worker | 1 vCPU, ~376 MB available | killed at 421 MB resident, in every variant tried |
| OCR of keyframes, 84 videos | 4 vCPU, 4 workers | 104 s; 1,076 text rows |
| Duplicate content in the upload listing | - | 45 of 204 rows were copies; each hash processed once |
| Language drift | tiny | 1 of 147 windows came out in the wrong script; redone with language forced |

## AI usage: baseline against optimised (v0.2, 18 Dec 2026)

`mediaintel budget` on the real library: 125 videos, 3.89 hours. Token counts follow Google's published rules
for Gemini (263 tokens per second of video, 258 per image up to 384 px) and chars/4 for text. Prices are
Anthropic's list prices on 3 Nov 2026 (routine model $0.10/$0.50 per million tokens, strong model $2/$10).
These are counted tokens and list prices, not a bill.

| Approach | Calls | Input tokens | Cost |
|---|---|---|---|
| Naive: whole video to the model, 5 passes, 2 models | 1,550 | 47.19 M | $106.78 |
| Whole video once to one strong model | 125 | 3.68 M | $8.36 |
| Optimised: local transcript + OCR + selected frames, routine model, 10% checked by the strong model | 138 | 157 k | $0.198 |
| Optimised, but all on the strong model | 125 | 157 k | $1.42 |

Against sending each video once: 95.7% fewer input tokens and 97.6% lower cost. The saving has a price: the
packed input covered 70.7% of detected scenes (74.1% where frames existed) before the keyframe fix below.
What it misses is mostly silent visual detail. The benchmark reports the missed categories so you can judge.

## Keyframe sampling fix (v0.2)

Keyframes v2 skipped real shots shorter than the minimum gap. v3 counts a shot by its own length (0.5 s or
more) and keeps shot starts ahead of filler frames when the per-video cap applies. Simulated on the real
library's detected cuts: scene coverage 74.1% to 83.2%, for 1,076 to 1,158 frames (+7.6%). Remaining misses:
66 in outros, 51 shots under 0.5 s, 29 in videos with more than 24 shots. Existing workspaces re-run only the
keyframe stage and the stages after it, because its version changed.

## Synthetic demo (this repo)

| Work | Hardware | Result |
|---|---|---|
| `ingest` of 2 new videos (2.9 MB) | 4 vCPU | 0.18 s |
| `run` without transcription (probe, audio, shots, keyframes, contact, OCR, cards, index) | 4 vCPU | 5.8 s for 24 s of video; peak 312 MB (OCR runtime) |
| second `ingest` + `run`, nothing new | 4 vCPU | 0.11 s + 0.07 s; 0 files re-hashed |
| tiny transcription of both demo videos | 1 vCPU, ~380 MB available | 2.4 s + 1.3 s, peak 295 MB |
| tiny word error rate against the exact demo script | same | 13 errors in 52 words (25 %). The voice is espeak-ng, which is robotic; on human speech tiny agreed with base on 94-96 % of words |

## Memory guard

`MODEL_NEED_MB` in `stages.py` holds the memory a model needs before it is loaded: tiny 280 MB, base 600 MB
(base failed at ~376 MB available), small 1,200 MB (*estimate*, never measured). If even tiny won't fit, the
stage fails with a clear message instead of being killed; the queue retries later.
In one test the guard refused a run with 199 MB available while `free` showed 359 MB a moment earlier: free
memory moves quickly on small workers, so `MI_FORCE_MODEL=tiny` exists for people who accept the risk.

## Reproducible CPU-Only Kernel Benchmarks (v0.2, 30 Dec 2026)

Reproduce locally on any machine without private media or GPU dependencies:

```bash
python scripts/run_benchmarks.py --iterations 5
```

Measured on `Python 3.12.10`, `Windows-11-10.0.26300-SP0`, synthetic 2.0 s 16 kHz mono 16-bit PCM WAV + 500/1,000 synthetic subtitle cues (`time.perf_counter()` + `tracemalloc`, 1 warmup + 5 timed iterations):

| Benchmark | Work | Median (ms) | p95 (ms) | Throughput (/s) | Peak heap (KiB) |
|---|---:|---:|---:|---:|---:|
| `wav_qc_analysis` | 2 audio_s | 2.861 | 4.635 | 699.0 | 815.9 |
| `wav_loudness_normalize` | 2 audio_s | 1.538 | 1.985 | 1,300.1 | 564.5 |
| `wav_acoustic_fingerprint` | 2 audio_s | 62.803 | 70.356 | 31.9 | 1039.6 |
| `subtitle_srt_roundtrip_qc` | 500 cues | 36.939 | 40.228 | 13,535.9 | 232.2 |
| `subtitle_sync_webvtt` | 500 cues | 18.572 | 25.980 | 26,922.0 | 158.9 |
| `speech_wer_cer_eval` | 90 words | 1484.254 | 1515.621 | 60.6 | 90.9 |
| `transcript_fts5_index` | 1000 cues | 2.261 | 2.395 | 442,360.4 | 10.1 |
| `transcript_fts5_search` | 50 queries | 14.260 | 15.986 | 3,506.3 | 242.6 |
| `timeline_edl_audacity_export` | 200 markers | 6.414 | 6.921 | 31,179.4 | 81.0 |
| `render_gate_and_storage_budget` | 1 deliverable | 18.498 | 19.345 | 54.1 | 816.0 |

### Measured Profiling-Driven Optimizations

- **`speech_metrics.py` Levenshtein DP:** Replacing the `O(N*M)` 2D DP table + `lambda` comparator in `_levenshtein_counts` with a two-row `O(M)` DP reduced peak heap from `59,919.9 KiB` → **`90.9 KiB` (`659×` less memory)** and median latency from `13,552.8 ms` → **`1,484.3 ms` (`9.1×` faster)**.
- **`qc.py` & `loudness.py` NumPy PCM Vectorization:** Replacing `struct.unpack` Python loops (and double-reading the WAV inside `normalize_wav_file`) with zero-copy `np.frombuffer(..., dtype="<i2")` cut `wav_qc_analysis` from `77.615 ms` → **`2.861 ms` (`27.1×` faster, `699×` real-time)**, `wav_loudness_normalize` from `255.643 ms` → **`1.538 ms` (`166.2×` faster, `1,300×` real-time)** with **`4.37×` lower peak heap** (`2,467.4` → `564.5 KiB`), and `render_gate_and_storage_budget` from `62.813 ms` → **`18.498 ms` (`3.40×` faster)**.
