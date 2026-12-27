# Contributing to mediaintel

Thank you for your interest in improving `mediaintel`!

## Development Setup

```bash
python -m pip install -e ".[dev]"
pytest -v
```

## Guidelines

- Preserve low-RAM operation (target: runs comfortably on 1–2 GB free RAM).
- Keep the core package lightweight; heavy engines (`faster-whisper`, `rapidocr-onnxruntime`) stay optional extras.
- Any change to `serve.py`, `drive.py`, or `ingest.py` must include regression tests covering untrusted inputs and path safety.
- Never commit media containing third-party personal data, OAuth tokens, or workspace caches.
