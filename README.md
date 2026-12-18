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
mediaintel --ws ws serve                   # http://127.0.0.1:8765
```

Optional `ws/config.json`:

```json
{"projects": {"Websites": ["hero", "booking"], "Solar": ["inverter", "panel"]},
 "resources": "resources.json"}
```

For new uploads, run `ingest` then `run` on the same folders whenever you like (or from a scheduler). Only new
content is processed and only its rows are added to the search index.

## Privacy

- The search page binds to 127.0.0.1 unless you pass `--host`.
- Card pages only accept a 32-character hex id, so paths can't be read through the server.
- Exports contain cards and transcripts, never frames or media.
- Transcripts of other people's videos are their words: keep a private library private.

## Tests

```bash
pip install -e ".[ocr,dev]" && pytest -q     # 18 tests; the end-to-end test needs ffmpeg
```

## Status

Version 0.1, private. Licence not chosen yet (see `LICENSE` and `docs/DISTRIBUTION.md`). Third-party licences:
`LICENSES.md`.
