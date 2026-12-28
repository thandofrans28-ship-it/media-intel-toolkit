# Changelog

## [Unreleased]

### Security
- Hardened `mediaintel.drive`: strictly validate `md5Checksum` against `^[0-9a-f]{32}$` before constructing inbox file paths (prevents CWE-22 path traversal from untrusted Drive API metadata), percent-encode Drive file IDs with `safe=""`, and enforce `https://` (or `127.0.0.1`/`localhost` for local tests) on API URLs.
- Added defensive security regression suite (`tests/test_drive_security.py`).

### Added
- GitHub Actions CI workflow (`.github/workflows/ci.yml`) testing Python 3.10 and 3.12 with FFmpeg.
- Open-source governance & onboarding templates (`SECURITY.md`, `CONTRIBUTING.md`, Issue/PR templates).
