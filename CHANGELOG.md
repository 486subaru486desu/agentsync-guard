# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-29

### Added
- `init` command generating `agentsync.yaml` and starter `.agents/rules.md`.
- `sync` command rendering shared rules to `AGENTS.md`, `GEMINI.md`, `CLAUDE.md`, and `.cursorrules` with `--dry-run`, `--target`, `--show-diff`, `--force`, CRLF/LF-safe hashing, and unmanaged/manual-edit conflict detection.
- Pre-sync privacy guard running automatically before `sync` (configurable via `audit.block_sync_on` or `--block-on` / `--no-audit`).
- `audit` command working standalone or with `agentsync.yaml`:
  - Detects common API keys/tokens and private key headers with automatic value redaction.
  - Detects Windows, macOS, and Linux home-directory absolute paths.
  - Scans full Git history across all refs for non-noreply Author/Committer emails and previously committed secrets/paths/custom terms.
  - Supports `--sensitive` / `--sensitive-file` for private term lists outside public config files.
  - Checks `.gitignore` coverage and flags tracked sensitive filenames (such as `.env`, `*.key`, `*.pem`).
  - Outputs Windows CP936/GBK-safe Rich tables or machine-readable `--json` reports with actionable cleanup commands.
- Cross-platform test suite and GitHub Actions CI workflow (Linux, Windows, macOS).
