# agentsync-guard

Sync AI coding assistant rules across **Codex**, **Gemini CLI**, **Claude Code**, and **Cursor** — with a built-in privacy auditor that checks your rule files, `.gitignore`, and full Git history before you sync or publish.

[![CI](https://github.com/486subaru486desu/agentsync-guard/actions/workflows/ci.yml/badge.svg)](https://github.com/486subaru486desu/agentsync-guard/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

## Why `agentsync-guard`?

Developers who switch between AI coding tools end up maintaining near-identical rule files (`AGENTS.md`, `GEMINI.md`, `CLAUDE.md`, `.cursorrules`). Worse, publishing or syncing a repository can accidentally expose:

- API keys, tokens, or private key headers (including secrets deleted in later commits)
- Non-noreply Author / Committer email addresses buried in Git history
- Machine-specific local paths (`C:\Users\...`, `/Users/...`, `/home/...`)
- Legacy account handles, internal codenames, or missing `.gitignore` entries

`agentsync-guard` solves both problems in one lightweight, cross-platform CLI:

1. **`init`** — Create a single source of truth (`agentsync.yaml` + `.agents/rules.md`).
2. **`sync`** — Render rules into `AGENTS.md`, `GEMINI.md`, `CLAUDE.md`, and `.cursorrules` with conflict detection, `--dry-run` diffs, and a **pre-sync privacy gate**.
3. **`audit`** — Scan rule files, `.gitignore`, tracked sensitive filenames, and full Git commit history (works standalone — no `agentsync.yaml` required).

## Features

- **Single source of truth** with optional per-tool `extra_file` overlays and custom target paths
- **Conflict detection**: refuses to silently overwrite unmanaged files or managed files edited manually outside `agentsync-guard` (CRLF/LF-safe on Windows)
- **Redacted privacy reports**: never prints raw secrets or full custom sensitive terms back into terminal or JSON output
- **Git history scanning**: checks all refs for non-noreply emails and previously committed secrets, paths, or custom terms
- **Windows & UTF-8 friendly**: handles Chinese/Unicode filenames, Windows backslash paths, and CP936/GBK consoles safely via ASCII-safe Rich output
- **CI ready**: deterministic exit codes (`0` pass, `1` risk/conflict, `2` config error) and `--json` output

## Installation

> **Note:** `v0.1.0` is currently installed from source. PyPI publishing (`pipx install agentsync-guard`) is planned after initial release verification.

Requires **Python 3.10+** and `git` (optional, required for Git history checks).

```bash
git clone https://github.com/486subaru486desu/agentsync-guard.git
cd agentsync-guard

# Using uv (recommended)
uv tool install .

# Or using pipx
pipx install .

# Or editable install for development
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

## Quick Start

### 1. Initialize a project

```bash
agentsync-guard init
```

Creates:
- `agentsync.yaml` — target mappings and privacy guard settings
- `.agents/rules.md` — your shared AI assistant rules

### 2. Preview and sync rules

```bash
# Preview unified diffs without writing files
agentsync-guard sync --dry-run

# Run pre-sync privacy check and generate AGENTS.md, GEMINI.md, CLAUDE.md, .cursorrules
agentsync-guard sync

# Sync only specific targets
agentsync-guard sync -t codex -t gemini
```

If an existing target file was written manually or modified after the last sync, `agentsync-guard` reports `[CONFLICT]` and leaves it untouched unless you pass `--force`.

### 3. Run a pre-publish privacy audit (standalone or with config)

```bash
# Audit rule files, .gitignore, and full Git history
agentsync-guard audit

# Scan every text file in the repository
agentsync-guard audit --all

# Check custom private terms without putting them in agentsync.yaml
agentsync-guard audit --all -s old-handle --sensitive-file .agentsync.terms.local

# Fail CI on any warning/info (including medium/low findings)
agentsync-guard audit --all --strict

# Machine-readable JSON output
agentsync-guard audit --all --json
```

## Example Output

```text
+--------------------------- agentsync-guard audit ----------------------------+
| Verdict: FAIL - Do NOT publish or sync yet - high-severity issues were       |
| found.                                                                       |
| Scanned: 2 file(s), 2 commit(s) | High: 1, Medium: 2, Low: 0                 |
| Root: /path/to/demo-repo                                                     |
+------------------------------------------------------------------------------+
+----------+-------------+--------------------------+--------------+-----------+
| Severity | Category    | Rule                     | Location     | Match     |
+----------+-------------+--------------------------+--------------+-----------+
| HIGH     | secret      | github-token             | abc1234:...  | ghp_AB... |
| MEDIUM   | git-email   | non-noreply-commit-email | 1 commit(s)  | dev@gm... |
| MEDIUM   | local-path  | windows-local-path       | AGENTS.md:3  | C:\Use... |
+----------+-------------+--------------------------+--------------+-----------+

Recommended next steps:
  - Inspect commit headers: git log --all --format="%h %an <%ae> | %cn <%ce>"
  - Use a GitHub noreply email: git config user.email "<id>+<username>@users.noreply.github.com"
  - Back up the repository, rotate any leaked credentials, and rewrite history with `git filter-repo` before making the repository public.
  - Revoke and rotate every flagged credential before publishing; deleting a file in a new commit does not remove it from git history.
```

> Tip: Replace this block with a screenshot or short terminal recording (for example using `vhs`) when tagging a release.

## Configuration (`agentsync.yaml`)

```yaml
version: 1
source: .agents/rules.md

targets:
  codex:
    enabled: true
    path: AGENTS.md
  gemini:
    enabled: true
    path: GEMINI.md
  claude:
    enabled: true
    path: CLAUDE.md
  cursor:
    enabled: true
    path: .cursorrules
  # Optional extra target example:
  # copilot:
  #   enabled: true
  #   path: .github/copilot-instructions.md
  #   extra_file: .agents/copilot.md

audit:
  scan_git_history: true
  check_gitignore: true
  block_sync_on: high   # high | medium | low | none
  sensitive_terms: []
  allowed_emails: []
  allowed_paths: []
  ignore_paths: []
  extra_gitignore_patterns: []
```

### Security Note on `sensitive_terms`

Do **not** commit real legacy handles, internal codenames, or private emails into a public `agentsync.yaml`. Instead, pass them at runtime with `--sensitive/-s` or store them in a gitignored file passed via `--sensitive-file`.

## Exit Codes

| Code | Meaning |
| :--- | :--- |
| `0` | Success / no findings at or above the configured threshold |
| `1` | Privacy audit blocked sync, threshold exceeded, or file conflict detected |
| `2` | Invalid configuration or command arguments |

## Roadmap (`v0.2.0`)

- Built-in presets for GitHub Copilot (`.github/copilot-instructions.md`), Windsurf (`.windsurfrules`), and Cursor scoped rules (`.cursor/rules/*.mdc`)
- `agentsync-guard hook install` for Git `pre-commit` integration
- `agentsync-guard status` to inspect drift across generated rule files without running a sync
- Optional `git filter-repo` dry-run cleanup plan generator
- PyPI release automation via GitHub Actions trusted publishing

## Development

```bash
uv venv
uv pip install -e ".[dev]"
uv run pytest
uv run ruff check src tests
```

## Contributing

Issues and pull requests are welcome — especially new AI tool presets, secret detection patterns with false-positive tests, and cross-platform fixes. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE)
