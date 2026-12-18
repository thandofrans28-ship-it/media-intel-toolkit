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
