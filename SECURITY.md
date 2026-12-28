# Security Policy

## Local-First Security Architecture

`mediaintel` is designed to process private video libraries locally on low-RAM hardware:
- The local web app (`serve.py`) binds to `127.0.0.1` by default, enforces `Host` header validation against DNS rebinding, requires a per-session CSRF token on mutating requests, and restricts card/media lookups to 32-character lowercase hex IDs (`^[0-9a-f]{32}$`).
- Google Drive ingestion (`drive.py`) reads `MI_DRIVE_TOKEN` strictly from environment variables (never written to disk or logs), validates `https://` (or local `127.0.0.1`/`localhost` test servers), enforces 32-char hex MD5 validation before writing files to the inbox, and percent-encodes file IDs (`safe=""`).

## Reporting a Vulnerability

Please report security vulnerabilities privately via GitHub Security Advisories rather than opening a public issue. Include reproduction steps, affected file(s), and expected vs. observed behaviour.
