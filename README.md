# mediaintel

Turn a folder of short videos into a searchable, cited knowledge base on an ordinary laptop or a 1 GB cloud
worker. Every answer points back to a file hash and a timestamp, so you can check it.

Built from a real job: 326 uploaded files, 159 of them unique, a connector that refused files over 10 MB, and a
worker with about 1 GB of memory. The measurements in `BENCHMARKS.md` come from that job and from the synthetic
demo in this repo.

## What it does

| Step | How | Why it matters |
|---|---|---|
| Ingest | content hash (md5, matches Google Drive's checksum); manifest of size + mtime | unchanged files are never re-hashed; duplicates are processed once |
| Unfinished uploads | `.part`, `.crdownload`, `.adding` names, empty files, files modified seconds ago are held back | a half-copied video never gets a bad transcript |
| Queue | attempts, last error, back-off of 1, 4 and 16 minutes, then gives up and says why | one broken file doesn't stop the rest |
| Metadata, shots, keyframes, contact sheet | FFmpeg scene detection, adaptive keyframes | see a video in one image |
| On-screen text | RapidOCR on keyframes (optional) | repo names and captions that speech misses |
| Transcription | faster-whisper, 120 s windows, model chosen from free memory, windows in an unlikely language redone with the main language forced | long files don't run out of memory; fixes drift seen in testing |
| Search | SQLite FTS5 with trigram tokens, local page on 127.0.0.1 only | OCR text with lost spaces still matches |
| Resources | your own list of tools with aliases for common mishearings, evidence timestamps | "Cloud Code" in a transcript still finds Claude Code |
| Quality | language drift, repeated lines, sparse speech, misheard product names | tells you which transcripts to redo |
| Reconcile | match outputs from other tools by hash, platform id, file name, then transcript text | reuse old work without trusting file names |
| Tasks | each verified resource mentioned in a video that fits one of your projects becomes a suggested task | knowledge turns into work items, not just notes |
| App (v0.2) | local web app: drag-and-drop upload with progress, queue with pause and resume, retry, tags, Ask, usage, history, export | the whole pipeline without the command line |
| Ask (v0.2) | answers come back as passages grouped by video, each with its hash and timestamp | every claim can be checked against the source |
| Drive ingest (v0.2) | lists a Drive folder, skips content already seen by its md5 without downloading, verifies each download | saves bandwidth; no half-downloaded file is processed |
| AI budget (v0.2) | packs transcript, deduplicated on-screen text and only the frames that add something; logs every AI call's tokens and cost | measured 97.6% lower spend than sending each video once (see `BENCHMARKS.md`) |

No step sends your media anywhere. Transcription and OCR run locally. Model weights download once from their
official sources.

## Quick start

```bash
pip install -e ".[transcribe,ocr]"        # Python 3.10-3.13
mediaintel doctor                          # ffmpeg, optional engines, free memory, model choice
mediaintel demo demo                       # two synthetic videos plus a duplicate copy
mediaintel --ws ws ingest demo             # waits 10 s for files still being copied; --settle 0 to skip
mediaintel --ws ws run                     # process the queue
mediaintel --ws ws search inverter
mediaintel --ws ws ask "which inverter checklist"   # passages with hash and timestamp
mediaintel --ws ws app --workers 2         # http://127.0.0.1:8765 : upload, queue, Ask, usage
mediaintel --ws ws budget                  # AI token and cost comparison for the library
```

Other v0.2 commands: `pause`, `resume`, `pack <md5>` (what an AI model would be sent for one video),
`usage`, `log-ai` (record a call made elsewhere), and `drive <folder-id>` with a token in `MI_DRIVE_TOKEN`
(`--dry-run` lists what would be fetched). `run --workers N` processes files in parallel; without it, N is chosen
from cores and free memory.

Optional `ws/config.json`:

```json
{"projects": {"Websites": ["hero", "booking"], "Solar": ["inverter", "panel"]},
 "resources": "resources.json"}
```

For new uploads, run `ingest` then `run` on the same folders whenever you like (or from a scheduler). Only new
content is processed and only its rows are added to the search index.

## Privacy

- The app binds to 127.0.0.1 unless you pass `--host`, checks the Host header, and refuses any change
  (upload, run, pause, tags) without the per-session token that it puts in its own page.
- Card pages only accept a 32-character hex id, so paths can't be read through the server.
- Exports contain cards and transcripts, never frames or media.
- Transcripts of other people's videos are their words: keep a private library private.

## Documentation & Benchmarks

- **Tutorial:** [`docs/TUTORIAL_AUDIO_QC_AND_SUBTITLES.md`](docs/TUTORIAL_AUDIO_QC_AND_SUBTITLES.md)
- **Audio Metrics Spec:** [`docs/AUDIO_METRICS_SPEC.md`](docs/AUDIO_METRICS_SPEC.md)
- **Reproducible CPU Benchmarks:** [`BENCHMARKS.md`](BENCHMARKS.md) (`python scripts/run_benchmarks.py --iterations 5`)

## Tests

```bash
pip install -e ".[ocr,dev]" && pytest -q     # end-to-end tests require ffmpeg
```

## Status & License

Version 0.2, released under the **MIT License** (see [`LICENSE`](LICENSE)). Third-party notices are documented in [`LICENSES.md`](LICENSES.md).
