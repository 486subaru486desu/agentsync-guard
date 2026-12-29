# agentsync-guard

Sync AI coding assistant rules across **Codex**, **Gemini CLI**, **Claude Code**, **Cursor**, **GitHub Copilot**, and **Windsurf** — with a built-in privacy auditor that checks your rule files, `.gitignore`, and full Git history before you sync or publish.

[![CI](https://github.com/486subaru486desu/agentsync-guard/actions/workflows/ci.yml/badge.svg)](https://github.com/486subaru486desu/agentsync-guard/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/486subaru486desu/agentsync-guard)](https://github.com/486subaru486desu/agentsync-guard/releases)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

![agentsync-guard terminal demo](assets/demo.svg)

## Why `agentsync-guard`?

Developers who switch between AI coding tools end up maintaining near-identical rule files (`AGENTS.md`, `GEMINI.md`, `CLAUDE.md`, `.cursorrules`, `.github/copilot-instructions.md`, `.windsurfrules`). Worse, publishing or syncing a repository can accidentally expose:

- API keys, tokens, or private key headers (including secrets deleted in later commits)
- Non-noreply Author / Committer email addresses buried in Git history
- Machine-specific local paths (`C:\Users\...`, `/Users/...`, `/home/...`)
- Legacy account handles, internal codenames, or missing `.gitignore` entries

`agentsync-guard` solves both problems in one lightweight, cross-platform CLI:

1. **`init`** — Create `agentsync.yaml` and `.agents/rules.md` (supports `--preset`, `--all-presets`, and `--from` to import existing rules).
2. **`sync`** — Render shared rules to all enabled AI tools with conflict detection, `--dry-run` diffs, and a **pre-sync privacy gate**.
3. **`status`** — Read-only drift check across generated targets (`IN-SYNC`, `OUTDATED`, `MISSING`, `UNMANAGED`, `MODIFIED`).
4. **`audit`** — Scan rule files, `.gitignore`, tracked sensitive filenames, and Git commit history (works standalone — no `agentsync.yaml` required).
5. **`hook`** — Install, inspect, or remove a managed Git `pre-commit` privacy hook without overwriting custom hooks.

## Built-in Presets

| Preset | Output Path | Default | Notes |
| :--- | :--- | :--- | :--- |
| `codex` | `AGENTS.md` | Enabled | Codex CLI / Desktop |
| `gemini` | `GEMINI.md` | Enabled | Gemini CLI |
| `claude` | `CLAUDE.md` | Enabled | Claude Code |
| `cursor` | `.cursorrules` | Enabled | Legacy Cursor rules file |
| `copilot` | `.github/copilot-instructions.md` | Optional | GitHub Copilot |
| `windsurf` | `.windsurfrules` | Optional | Windsurf |
| `cursor-mdc` | `.cursor/rules/agentsync.mdc` | Optional | Includes YAML frontmatter (`alwaysApply: true`) |

## Installation

Requires **Python 3.10+** and `git` (optional, required for Git history checks and `hook` commands).

```bash
# Quick install from GitHub with uv (recommended)
uv tool install git+https://github.com/486subaru486desu/agentsync-guard.git@v0.2.0

# Or with pipx
pipx install git+https://github.com/486subaru486desu/agentsync-guard.git@v0.2.0

# Or editable install for development
git clone https://github.com/486subaru486desu/agentsync-guard.git
cd agentsync-guard
uv venv
uv pip install -e ".[dev]"
```

> PyPI Trusted Publishing (`.github/workflows/release.yml`) is ready for one-command `pipx install agentsync-guard` once PyPI registration is enabled.

## Quick Start

### 1. Initialize (or migrate an existing project)

```bash
# Starter setup (codex, gemini, claude, cursor)
agentsync-guard init

# Enable all built-in presets including Copilot, Windsurf, and Cursor .mdc
agentsync-guard init --all-presets

# Migrate an existing AGENTS.md into .agents/rules.md
agentsync-guard init --from AGENTS.md --preset codex --preset gemini --preset copilot
```

### 2. Preview, sync, and check drift

```bash
# Preview unified diffs without writing files
agentsync-guard sync --dry-run

# Run pre-sync privacy check and generate all enabled target files
agentsync-guard sync

# Read-only drift check (exit code 1 if any target is outdated, missing, or modified)
agentsync-guard status
agentsync-guard status --show-diff
```

If an existing target file was written manually or modified after the last sync, `agentsync-guard` reports `[CONFLICT]` and leaves it untouched unless you pass `--force`.

### 3. Run a pre-publish privacy audit (standalone or with config)

```bash
# Audit rule files, .gitignore, and full Git history
agentsync-guard audit

# Scan every text file in the repository
agentsync-guard audit --all

# Limit Git history scan on very large repositories
agentsync-guard audit --all --max-commits 200

# Check custom private terms without putting them in agentsync.yaml
agentsync-guard audit --all -s old-handle --sensitive-file .agentsync.terms.local

# Fail CI on any warning/info (including medium/low findings)
agentsync-guard audit --all --strict

# Machine-readable JSON output
agentsync-guard audit --all --json
```

To explicitly ignore a known false-positive line, add the inline comment `agentsync-guard:ignore` on that line.

### 4. Install a Git `pre-commit` privacy hook

```bash
agentsync-guard hook install            # Rule files, fast pre-commit check
agentsync-guard hook install --all      # All repository text files
agentsync-guard hook status
agentsync-guard hook uninstall
```

Existing custom `pre-commit` hooks are never overwritten or deleted unless you pass `--force`.

## Secret & Privacy Checks

- **Credentials (HIGH, always redacted in output)**: OpenAI (`sk-`), Anthropic (`sk-ant-`), GitHub (`ghp_`/`gho_`/`github_pat_`), GitLab (`glpat-`), Google (`AIza`), AWS (`AKIA`/`ASIA`), Slack (`xox*`), Hugging Face (`hf_`), PyPI (`pypi-`), npm (`npm_`), Stripe live (`sk_live_`/`rk_live_`), SendGrid (`SG.`), private key headers, and generic non-placeholder assignments.
- **Custom sensitive terms (HIGH, redacted)**: passed via `--sensitive`, `--sensitive-file`, or `audit.sensitive_terms`.
- **Tracked sensitive filenames (HIGH)**: flags `.env`, `.env.*` (except `.example`/`.sample`/`.template`/`.dist`), `*.key`, `*.pem`, `credentials.json`, `token.json`, `auth.json`, and SSH private keys tracked in Git.
- **Local home paths (MEDIUM)**: Windows, macOS, and Linux user directory paths (placeholder segments and regex sources are ignored).
- **Git commit emails (MEDIUM)**: non-noreply Author/Committer emails across reachable commits.
- **`.gitignore` coverage (MEDIUM/LOW)**: warns when `.gitignore` is missing or omits common sensitive patterns.

> **Security tip:** Do not commit real legacy handles, internal codenames, or private emails into a public `agentsync.yaml`. Pass them via `--sensitive` or a gitignored `--sensitive-file`.

## GitHub Actions Snippet

```yaml
- name: Check AI rule drift and privacy
  run: |
    pip install git+https://github.com/486subaru486desu/agentsync-guard.git@v0.2.0
    agentsync-guard status
    agentsync-guard audit --all --strict
```

## Exit Codes

| Code | Meaning |
| :--- | :--- |
| `0` | Success / all targets in sync / no findings at or above the threshold |
| `1` | Privacy audit blocked sync, threshold exceeded, drift found, or conflict/refusal |
| `2` | Invalid configuration, missing Git repo, or bad arguments |

## Development

```bash
uv venv
uv pip install -e ".[dev]"
uv run pytest
uv run ruff check src tests
```

## Contributing & Security

Issues and pull requests are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md). To report a security issue privately, see [SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE)
