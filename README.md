# agentsync-guard

**English** | [简体中文](README.zh-CN.md)

Sync AI coding assistant rules across **Codex**, **Gemini CLI**, **Claude Code**, **Cursor**, **GitHub Copilot**, **Windsurf**, **Cline**, **OpenCode**, **Roo Code**, and **Aider** — with built-in privacy auditing and local MCP config checks.

[![CI](https://github.com/486subaru486desu/agentsync-guard/actions/workflows/ci.yml/badge.svg)](https://github.com/486subaru486desu/agentsync-guard/actions/workflows/ci.yml)
[![privacy guard](assets/privacy-badge.svg)](https://github.com/486subaru486desu/agentsync-guard)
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

1. **`init`** — Create `agentsync.yaml` and `.agents/rules.md` (supports `--preset`, `--all-presets`, `--template python|ts|fullstack`, and `--from`).
2. **`sync` / `pull`** — Bidirectional rule sync across AI tools with conflict detection, `--dry-run` diffs, and pre-sync/pre-pull privacy gates.
3. **`status`** — Read-only drift check across generated targets (`IN-SYNC`, `OUTDATED`, `MISSING`, `UNMANAGED`, `MODIFIED`).
4. **`audit`** — Scan rule files, staged diffs (`--staged`), `.gitignore`, tracked sensitive filenames, and Git history. Supports `--json`, `--sarif`, `--html`, and `--baseline`.
5. **`clean-plan`** — Generate safe, copy-pasteable cleanup commands (backup, mailmap, `git filter-repo`, `--fix-gitignore`) without rewriting history automatically.
6. **`hook`** — Install, inspect, or remove a managed Git `pre-commit` hook (defaults to fast `--staged` mode).
7. **`mcp-audit`** — Validate project MCP JSON configs for syntax errors, missing binaries on `PATH`, hardcoded secrets, and local paths.
8. **`doctor`** — One-command workspace health dashboard across Git email, rule sync, hook status, privacy audit, and MCP configs.
9. **`web`** — Edit shared rules, select tools, review per-file diffs and inspect privacy findings in a local browser.

## Local web dashboard

![Rule editor and sync targets in the local dashboard](assets/dashboard.png)

The dashboard is available in the development checkout. The pinned v0.7.1 release predates it. After the editable install below, try a temporary project or open a project that already has `agentsync.yaml` and a source file.

```bash
# Discard the demo files on exit
agentsync-guard web --demo

# Open a project, or supply its directory as an argument
agentsync-guard web
agentsync-guard web ./my-project --port 8765 --no-open
```

1. Edit the Markdown. **Save rules** previews a source-only change. **Preview sync** includes the draft and the selected enabled targets. Checkboxes apply to this batch and leave the YAML configuration alone.
2. Switch between files in the diff, then confirm. Conflicts, stale previews, blocking findings and incomplete checks prevent writes. The dashboard always blocks high-severity findings, even if the CLI threshold is disabled. Each file is replaced individually.
3. Open **Privacy audit** to inspect the on-disk rule scan. **Scan all files** also checks project text files and follows the configured Git history setting. The dashboard lists up to 200 findings and omits matched values.

The server listens on `127.0.0.1` and uses a fresh local access link on each launch. Keep the full URL private. Press Ctrl+C in the terminal to stop the server. The interface bundles its assets and needs no Node.js installation. For sources over 512,000 UTF-8 bytes or a file diff over 200,000 characters, use the CLI.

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
| `cline` | `.clinerules` | Optional | Cline |
| `opencode` | `OPENCODE.md` | Optional | OpenCode |
| `roo` | `.roorules` | Optional | Roo Code |
| `aider` | `CONVENTIONS.md` | Optional | Aider |

### Modular Includes & Per-Tool Conditional Blocks

Inside `.agents/rules.md`, reuse snippets and tailor guidance per assistant without duplicating files:

```markdown
<!-- @include .agents/rules.d/security.md -->

<!-- @only codex,claude -->
Prefer running `pytest -q` before proposing a patch.
<!-- @endonly -->

<!-- @exclude cursor -->
Use concise terminal diffs when summarizing edits.
<!-- @endexclude -->
```

## Installation

Requires **Python 3.10+** and `git` (optional, required for Git history checks and `hook` commands).

```bash
# Quick install from GitHub with uv (recommended)
uv tool install git+https://github.com/486subaru486desu/agentsync-guard.git@v0.7.1

# Or with pipx
pipx install git+https://github.com/486subaru486desu/agentsync-guard.git@v0.7.1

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

# Pick a starter rule template (default | python | ts | fullstack)
agentsync-guard presets
agentsync-guard init --template python

# Migrate an existing AGENTS.md into .agents/rules.md
agentsync-guard init --from AGENTS.md --preset codex --preset gemini --preset copilot
```

### 2. Preview, sync, and check drift

```bash
# Preview unified diffs without writing files
agentsync-guard sync --dry-run

# Run pre-sync privacy check and generate all enabled target files
agentsync-guard sync

# Hold back every selected file when one conflicts (development branch)
agentsync-guard sync --abort-on-conflict

# Auto-sync rules on save (with pre-sync privacy check)
agentsync-guard watch

# Read-only drift check (exit code 1 if any target is outdated, missing, or modified)
agentsync-guard status
agentsync-guard status --show-diff
agentsync-guard status --json

# Bidirectional sync: pull edits from AGENTS.md back into .agents/rules.md
agentsync-guard pull codex --dry-run
agentsync-guard pull codex
agentsync-guard sync
```

#### Handling conflicts and automation

The following changes are available in the development checkout. The pinned v0.7.1 release above predates them.

- **Keep tools together.** By default, `sync` skips files with local edits and updates the others. Use `sync --abort-on-conflict` or `watch --abort-on-conflict` to skip the entire selected batch on a conflict. For example, `sync -t codex -t claude --abort-on-conflict` checks those two targets for conflicts. This option is incompatible with `--force`. Each file is replaced individually, so a later disk error can still leave earlier writes in place.
- **Protect the shared source.** `pull` reports a conflict if the shared rules have diverged from the managed target's last sync, if pulling would flatten includes or conditional blocks, or if the target has a custom header or extra file. Inspect `pull codex --dry-run` and merge edits into the relevant source file. Use `pull codex --force` only to replace the whole source. An unmanaged input has no recorded checksum for detecting divergence.
- **Check drift in CI.** `status --json` returns a `drifted` boolean, a `summary` of counts by state and a `targets` list with each name, path and state. Exit codes are 0 for clean, 1 for drift and 2 for errors. JSON excludes rule bodies and cannot be combined with `--show-diff`.
- **Follow nested rules.** The default audit and watcher follow project-relative `@include` files, including paths outside `.agents/`. Before writing or previewing changes, `sync`, `watch` and `pull` also check the proposed text. Excluding an input from workspace scanning does not exempt the rendered output. `--force` preserves the privacy check.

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

# Fast check on staged additions only (ideal for pre-commit)
agentsync-guard audit --staged

# Snapshot existing findings into a baseline so CI only blocks new leaks
agentsync-guard audit --all --write-baseline .agentsync-baseline.json
agentsync-guard audit --all --baseline .agentsync-baseline.json --strict

# Machine-readable JSON, SARIF 2.1.0, offline HTML report, or SVG badge
agentsync-guard audit --all --json
agentsync-guard audit --all --sarif > agentsync-guard.sarif
agentsync-guard audit --all --html report.html
agentsync-guard audit --all --badge privacy-badge.svg

# Preview and apply safe working-tree redaction for local paths & custom terms
agentsync-guard sanitize --all -s old-handle
agentsync-guard sanitize --all -s old-handle --apply

# Generate copy-pasteable cleanup steps (and optionally patch .gitignore)
agentsync-guard clean-plan --noreply-email "<id>+<username>@users.noreply.github.com"
agentsync-guard clean-plan --fix-gitignore -o CLEANUP.md
```

To explicitly ignore a known false-positive line, add the inline comment `agentsync-guard:ignore` on that line.

### 4. Install a Git `pre-commit` privacy hook

```bash
agentsync-guard hook install            # Fast --staged check on every commit
agentsync-guard hook install --all      # All repository text files
agentsync-guard hook status
agentsync-guard hook uninstall
```

Existing custom `pre-commit` hooks are preserved unless you pass `--force`.

### 5. Validate project MCP configuration files

```bash
agentsync-guard mcp-audit
agentsync-guard mcp-audit --file .cursor/mcp.json --strict
agentsync-guard mcp-audit --json
```

### 6. Run the unified workspace doctor

![agentsync-guard doctor dashboard](assets/doctor.svg)

```bash
agentsync-guard doctor
agentsync-guard doctor --all --strict
agentsync-guard doctor --json
```

## Secret & Privacy Checks

- **Credentials (HIGH, always redacted in output)**: OpenAI (`sk-`), Anthropic (`sk-ant-`), GitHub (`ghp_`/`gho_`/`github_pat_`), GitLab (`glpat-`), Google (`AIza`), AWS (`AKIA`/`ASIA`), Slack (`xox*`), Hugging Face (`hf_`), PyPI (`pypi-`), npm (`npm_`), Stripe live (`sk_live_`/`rk_live_`), SendGrid (`SG.`), private key headers, and generic non-placeholder assignments.
- **Custom sensitive terms (HIGH, redacted)**: passed via `--sensitive`, `--sensitive-file`, or `audit.sensitive_terms`.
- **Tracked sensitive filenames (HIGH)**: flags `.env`, `.env.*` (except `.example`/`.sample`/`.template`/`.dist`), `*.key`, `*.pem`, `credentials.json`, `token.json`, `auth.json`, and SSH private keys tracked in Git.
- **Local home paths (MEDIUM)**: Windows, macOS, and Linux user directory paths (placeholder segments and regex sources are ignored).
- **Git commit emails (MEDIUM)**: non-noreply Author/Committer emails across reachable commits.
- **`.gitignore` coverage (MEDIUM/LOW)**: warns when `.gitignore` is missing or omits common sensitive patterns.

> **Security tip:** Do not commit real legacy handles, internal codenames, or private emails into a public `agentsync.yaml`. Pass them via `--sensitive` or a gitignored `--sensitive-file`.

## GitHub Actions (Composite Action)

```yaml
- uses: actions/checkout@v4
- uses: 486subaru486desu/agentsync-guard@v0.7.1
  with:
    mode: both        # audit | status | both
    args: --all --strict
```

Upload SARIF findings to GitHub Code Scanning by setting `sarif-file: agentsync-guard.sarif` (with `continue-on-error: true`) and passing it to `github/codeql-action/upload-sarif@v3`.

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
