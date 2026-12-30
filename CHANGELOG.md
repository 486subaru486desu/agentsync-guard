# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.8.0] - 2026-12-30

### Added
- Local `web` dashboard with a bilingual editor, light and dark themes, target selection, per-file diff review, privacy checks, and an isolated `--demo` workspace.
- `sync --abort-on-conflict` and `watch --abort-on-conflict` to skip a batch when a selected target conflicts.
- `status --json` for machine-readable drift counts and per-target states without rule text.

### Changed
- Include the Chinese README, documentation images and the action metadata used by the tests in the source distribution.
- Validate all selected outputs before writing, expand shared includes once per batch, and replace each file through a temporary sibling.
- Guard `pull` against divergent managed sources, flattened directives and target-specific overlays. Use `pull --force` to explicitly replace the full source.

### Fixed
- Keep old and new lines separate in unified diffs when a file has no trailing newline.
- Audit proposed sync, watch and pull content before displaying diffs or writing. Follow nested project includes in the default rule scan and watcher.
- Refresh a stale checksum after a plain pull when the rest of the target already matches.
- Keep rule errors in the doctor report and avoid re-reading ignore patterns for every line of Git history.

## [0.7.1] - 2026-12-29

### Added
- Dogfood privacy status badge (`assets/privacy-badge.svg`) generated with `agentsync-guard audit --all --strict --badge assets/privacy-badge.svg` and embedded in both English and Chinese README headers.

## [0.7.0] - 2026-12-29

### Added
- `agentsync-guard watch`: dependency-free polling watcher that auto-runs privacy-gated rule syncing whenever `agentsync.yaml`, `.agents/rules.md`, `.agents/rules.d/*.md`, or `extra_file` overlays change.
- `agentsync-guard sanitize`: dry-run-by-default working-tree sanitizer replacing local home usernames with `<user>` and custom sensitive terms with `[REDACTED]` (apply with `--apply`, respects `agentsync-guard:ignore` and never rewrites Git history).
- `audit --badge privacy-badge.svg`: generates a shields.io-style flat SVG status badge (`PASS` / `WARN` / `FAIL`) for repository READMEs.
- Detection rules for `jwt-token` and `db-connection-string` (redacts password while skipping common placeholders such as `password`, `pass`, `example`, and `${ENV_VAR}`).
- Dedicated `.agentsync-guardignore` glob exclusion file support in `audit` and `sanitize`.

## [0.6.0] - 2026-12-29

### Added
- `agentsync-guard presets` command listing all 11 built-in AI assistant presets and 4 starter rule templates.
- `audit --github-summary` option appending a compact redacted Markdown summary table to `GITHUB_STEP_SUMMARY`.
- Marketplace-ready `action.yml` with unique name, `working-directory`, `mcp-audit`/`doctor` modes, structured outputs (`verdict`, `high-count`, `medium-count`, `low-count`, `sarif-file`), and automatic `GITHUB_STEP_SUMMARY` integration.
- `assets/doctor.svg` terminal dashboard illustration embedded in both English and Chinese READMEs.
- `CODE_OF_CONDUCT.md` (Contributor Covenant 2.1) and `.github/PULL_REQUEST_TEMPLATE.md` bringing GitHub Community Profile health to 100%.

## [0.5.0] - 2026-12-29

### Added
- `agentsync-guard doctor` unified workspace health check summarizing Git commit email safety, rule target drift, pre-commit hook status, privacy audit findings, and local MCP config health (supports `--all`, `--no-history`, `--max-commits`, `--strict`, and `--json`).
- Offline self-contained HTML report export via `audit --html report.html` with automatic dark/light theme support, severity filter buttons, strict XSS escaping, and redacted values.
- Built-in rule starter templates via `init --template default | python | ts | fullstack` (explicitly mutually exclusive with `--from`).

### Fixed
- Hardened generated Git `pre-commit` hooks to check local `.venv` binaries and verify `import agentsync_guard` before invoking `python3`/`python`, preventing false commit failures on multi-Python machines.

## [0.4.0] - 2026-12-29

### Added
- `agentsync-guard mcp-audit` command validating project MCP JSON configs (`.mcp.json`, `.cursor/mcp.json`, `.vscode/mcp.json`, `.gemini/settings.json`, `claude_desktop_config.json`) for JSON syntax errors, missing command binaries, hardcoded credentials, and local paths (supports `--file`, `--no-commands`, `--json`, `--sarif`, `--strict`).
- Modular rule composition via `<!-- @include path/to/snippet.md -->` (with path-traversal and circular-include guards).
- Target-specific conditional rule blocks via `<!-- @only codex,claude --> ... <!-- @endonly -->` and `<!-- @exclude cursor --> ... <!-- @endexclude -->`.
- Four additional built-in presets: `cline` (`.clinerules`), `opencode` (`OPENCODE.md`), `roo` (`.roorules`), and `aider` (`CONVENTIONS.md`) — 11 presets total.
- Simplified Chinese README (`README.zh-CN.md`) linked from `README.md`.

## [0.3.0] - 2026-12-29

### Added
- Bidirectional rule sync with `agentsync-guard pull <target-or-path>`: pulls edits back into `.agents/rules.md` (stripping managed headers and frontmatter) with `--dry-run` diff preview and pre-pull privacy checks.
- Fast staged-diff scanning (`audit --staged`) inspecting only newly added staged lines and staged sensitive filenames; `hook install` now defaults to `--staged`.
- Safe remediation planning (`agentsync-guard clean-plan`) generating step-by-step backup, credential rotation, `git rm --cached`, `git filter-repo --mailmap`, and `--replace-text` commands, plus idempotent `--fix-gitignore`.
- Baseline suppression (`audit --write-baseline` / `--baseline`) storing redacted SHA-256 fingerprints so CI only blocks newly introduced findings.
- SARIF 2.1.0 output (`audit --sarif`) for GitHub Code Scanning integration.
- Reusable Composite GitHub Action (`action.yml`) for one-step `audit` and `status` checks in CI.

## [0.2.0] - 2026-12-29

### Added
- Built-in presets for GitHub Copilot (`.github/copilot-instructions.md`), Windsurf (`.windsurfrules`), and scoped Cursor rules (`.cursor/rules/agentsync.mdc` with preserved YAML frontmatter) — closes #1.
- `init --preset`, `init --all-presets`, and `init --from <file>` to import existing rule files into `.agents/rules.md` while stripping legacy managed headers and frontmatter.
- `agentsync-guard hook install | uninstall | status` commands for managing a Git `pre-commit` privacy hook (respecting `core.hooksPath` and refusing to overwrite custom hooks without `--force`) — closes #2.
- `agentsync-guard status` read-only drift checker (`IN-SYNC`, `OUTDATED`, `MISSING`, `UNMANAGED`, `MODIFIED`) with CI-friendly exit codes — closes #3.
- PyPI Trusted Publishing (OIDC) release workflow in `.github/workflows/release.yml` (gated behind `vars.PYPI_PUBLISH_ENABLED == 'true'`).
- Additional secret detection patterns: GitLab PAT (`glpat-`), PyPI (`pypi-`), npm (`npm_`), Stripe live keys (`sk_live_` / `rk_live_`), and SendGrid (`SG.`).
- Inline suppression marker (`agentsync-guard:ignore`) and `--max-commits` limit for large repositories.
- Additional default rule scan targets: `.clinerules`, `OPENCODE.md`, and `opencode.json`.
- `.gitattributes` (consistent LF endings), `SECURITY.md`, and terminal demo SVG (`assets/demo.svg`).

### Fixed
- Reduced macOS CI matrix concurrency (1 runner on Python 3.12 instead of 4 concurrent jobs) and added `timeout-minutes`, `concurrency`, and least-privilege `permissions: contents: read` to prevent GitHub Actions queue cancellations.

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
