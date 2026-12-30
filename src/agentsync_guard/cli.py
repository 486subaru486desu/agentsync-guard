"""Typer CLI entry point for ``agentsync-guard``."""

from __future__ import annotations

import json
import os
import sys
from collections import Counter
from pathlib import Path
from typing import Annotated

import typer
from rich import box
from rich.table import Table

from agentsync_guard import __version__
from agentsync_guard.audit import load_sensitive_terms_file, run_audit, run_staged_audit
from agentsync_guard.badge import write_badge_svg
from agentsync_guard.baseline import load_baseline, write_baseline
from agentsync_guard.clean_plan import build_clean_plan, fix_gitignore
from agentsync_guard.config import (
    BUILTIN_PRESETS,
    DEFAULT_CONFIG_NAME,
    DEFAULT_ENABLED_PRESETS,
    AppConfig,
    ConfigError,
    load_config,
    parse_severity_or_none,
    resolve_safe_relative_path,
)
from agentsync_guard.doctor import render_doctor_report, run_doctor
from agentsync_guard.hooks import HookError, hook_status, install_hook, uninstall_hook
from agentsync_guard.html_report import write_html_report
from agentsync_guard.mcp_audit import run_mcp_audit
from agentsync_guard.models import Severity
from agentsync_guard.reporter import make_console, render_audit_report, render_sync_results
from agentsync_guard.rules import (
    RuleCheck,
    inspect_status,
    pull_rules_from_target,
    strip_managed_and_frontmatter,
    sync_rules,
)
from agentsync_guard.sanitize import sanitize_workspace
from agentsync_guard.sarif import render_sarif_json
from agentsync_guard.summary import append_markdown_summary
from agentsync_guard.templates import RULE_TEMPLATES, build_config_yaml
from agentsync_guard.watcher import watch_loop

app = typer.Typer(
    name="agentsync-guard",
    help=(
        "Sync AI coding assistant rules across Codex, Gemini CLI, Claude Code, Cursor, "
        "Copilot, and Windsurf with built-in privacy auditing."
    ),
    no_args_is_help=True,
    add_completion=False,
)

hook_app = typer.Typer(
    name="hook",
    help="Install, inspect, or remove the managed Git pre-commit privacy hook.",
    no_args_is_help=True,
)
app.add_typer(hook_app, name="hook")


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"agentsync-guard {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            "-V",
            callback=_version_callback,
            is_eager=True,
            help="Show version and exit.",
        ),
    ] = False,
) -> None:
    """Sync multi-agent coding rules safely."""


@app.command()
def version() -> None:
    """Show installed agentsync-guard version."""
    typer.echo(f"agentsync-guard {__version__}")


@app.command()
def presets() -> None:
    """List built-in AI assistant rule presets and starter templates."""
    console = make_console()
    preset_table = Table(
        title="Built-in Presets",
        box=box.ASCII,
        show_header=True,
        header_style="bold",
    )
    preset_table.add_column("Preset", no_wrap=True)
    preset_table.add_column("Output Path")
    preset_table.add_column("Default", no_wrap=True)
    preset_table.add_column("Notes")

    defaults = set(DEFAULT_ENABLED_PRESETS)
    for name, spec in BUILTIN_PRESETS.items():
        notes = "Includes YAML frontmatter" if spec.frontmatter else ""
        preset_table.add_row(
            name,
            spec.path,
            "yes" if name in defaults else "no",
            notes,
        )
    console.print(preset_table)
    console.print(f"\nStarter templates (`init --template`): {', '.join(RULE_TEMPLATES.keys())}")


@app.command()
def init(
    path: Annotated[
        Path,
        typer.Argument(help="Target project directory to initialize."),
    ] = Path("."),
    force: Annotated[
        bool,
        typer.Option("--force", "-f", help="Overwrite existing config and starter rule files."),
    ] = False,
    presets: Annotated[
        list[str] | None,
        typer.Option(
            "--preset",
            "-p",
            help=(
                "Built-in target preset to enable (repeatable). "
                f"Available: {', '.join(BUILTIN_PRESETS.keys())}."
            ),
        ),
    ] = None,
    all_presets: Annotated[
        bool,
        typer.Option("--all-presets", help="Enable all built-in AI assistant presets."),
    ] = False,
    import_from: Annotated[
        Path | None,
        typer.Option(
            "--from",
            "-F",
            help="Import an existing rule file (e.g. AGENTS.md) as .agents/rules.md.",
        ),
    ] = None,
    template: Annotated[
        str,
        typer.Option(
            "--template",
            "-T",
            help=f"Starter rules template ({', '.join(RULE_TEMPLATES.keys())}).",
        ),
    ] = "default",
) -> None:
    """Create ``agentsync.yaml`` and starter (or imported) ``.agents/rules.md``."""
    console = make_console()
    root = path.resolve()
    if not root.exists():
        root.mkdir(parents=True, exist_ok=True)

    template_key = template.strip().lower()
    if template_key not in RULE_TEMPLATES:
        console.print(
            f"[bold red][ERROR][/bold red] Unknown template '{template}'. "
            f"Available: {', '.join(RULE_TEMPLATES.keys())}."
        )
        raise typer.Exit(code=2)
    if import_from is not None and template_key != "default":
        console.print(
            "[bold red][ERROR][/bold red] Choose either --from or --template, not both."
        )
        raise typer.Exit(code=2)

    selected_presets: list[str] | None = None
    if all_presets:
        selected_presets = list(BUILTIN_PRESETS.keys())
    elif presets:
        normalized = [item.strip().lower() for item in presets if item.strip()]
        unknown = sorted(set(normalized) - set(BUILTIN_PRESETS.keys()))
        if unknown:
            console.print(
                f"[bold red][ERROR][/bold red] Unknown preset(s): {', '.join(unknown)}. "
                f"Available: {', '.join(BUILTIN_PRESETS.keys())}."
            )
            raise typer.Exit(code=2)
        selected_presets = list(dict.fromkeys(normalized))

    rules_content = RULE_TEMPLATES[template_key]
    imported_label: str | None = None
    if import_from is not None:
        source_candidate = import_from if import_from.is_absolute() else root / import_from
        if not source_candidate.is_file():
            console.print(
                f"[bold red][ERROR][/bold red] Import source file not found: {source_candidate}"
            )
            raise typer.Exit(code=2)
        raw_import = source_candidate.read_text(encoding="utf-8-sig")
        cleaned = strip_managed_and_frontmatter(raw_import)
        if not cleaned.strip():
            console.print(
                f"[bold red][ERROR][/bold red] Import source file is empty: {source_candidate}"
            )
            raise typer.Exit(code=2)
        rules_content = cleaned
        imported_label = str(import_from)

    config_path = root / DEFAULT_CONFIG_NAME
    source_path = root / ".agents" / "rules.md"
    config_yaml = build_config_yaml(selected_presets)

    created: list[str] = []
    skipped: list[str] = []

    for dest, content, label in (
        (config_path, config_yaml, DEFAULT_CONFIG_NAME),
        (source_path, rules_content, ".agents/rules.md"),
    ):
        if dest.exists() and not force:
            skipped.append(label)
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        created.append(label)

    if created:
        console.print(f"[green][OK][/green] Created: {', '.join(created)}")
        if imported_label and ".agents/rules.md" in created:
            console.print(f"[green][IMPORT][/green] Imported rules from: {imported_label}")
    if skipped:
        console.print(
            f"[yellow][SKIP][/yellow] Already exists (use --force to overwrite): "
            f"{', '.join(skipped)}"
        )

    console.print("\nNext steps:")
    console.print("  1. Review .agents/rules.md and agentsync.yaml.")
    console.print("  2. Preview changes: agentsync-guard sync --dry-run")
    console.print("  3. Run privacy audit: agentsync-guard audit --all")


@app.command()
def status(
    path: Annotated[
        Path,
        typer.Argument(help="Project directory containing agentsync.yaml."),
    ] = Path("."),
    config_file: Annotated[
        Path | None,
        typer.Option("--config", "-c", help="Path to agentsync.yaml."),
    ] = None,
    targets: Annotated[
        list[str] | None,
        typer.Option("--target", "-t", help="Check only selected target(s). Repeatable."),
    ] = None,
    show_diff: Annotated[
        bool,
        typer.Option("--show-diff", help="Print unified diffs for out-of-sync files."),
    ] = False,
    as_json: Annotated[
        bool,
        typer.Option("--json", help="Print target states as JSON without rule contents."),
    ] = False,
) -> None:
    """Inspect drift across generated rule files without modifying anything."""
    console = make_console()
    root = path.resolve()
    try:
        config = load_config(root, config_file, required=True)
        if as_json and show_diff:
            raise ConfigError("Choose either --json or --show-diff.")
        results = inspect_status(root, config, only_targets=targets, include_diff=show_diff)
    except ConfigError as exc:
        if as_json:
            # A YAML parser error can quote a private line from the configuration.
            error = "Choose either --json or --show-diff." if show_diff else (
                "Unable to inspect rules. Run status without --json for details."
            )
            typer.echo(json.dumps({"error": error}))
        else:
            console.print(f"[bold red][ERROR][/bold red] {exc}")
        raise typer.Exit(code=2) from exc

    drifted = any(item.status not in ("in-sync", "skipped") for item in results)
    if as_json:
        report = {
            "drifted": drifted,
            "summary": Counter(item.status for item in results),
            "targets": [
                {"name": item.name, "path": item.path, "status": item.status}
                for item in results
            ],
        }
        typer.echo(json.dumps(report, indent=2))
    else:
        render_sync_results(results, show_diff=show_diff)
    if drifted:
        raise typer.Exit(code=1)


def _privacy_gate(
    root: Path,
    config: AppConfig,
    operation: str,
    threshold: Severity | None,
    extra_terms: list[str] | None = None,
) -> RuleCheck:
    """Check the workspace and the rendered text before displaying diffs or writing."""

    def check(proposed: dict[Path, str]) -> None:
        report = run_audit(
            root,
            config,
            scan_history=None if operation == "sync" else False,
            check_gitignore=False if operation == "pull" else None,
            extra_sensitive_terms=extra_terms,
            proposed_rules=proposed,
        )
        console = make_console()
        if report.exceeds_threshold(threshold):
            console.print(
                f"[bold red][BLOCKED][/bold red] Pre-{operation} privacy audit stopped "
                "the update. Fix the issues below and try again."
            )
            render_audit_report(report, as_json=False)
            raise typer.Exit(code=1)
        if report.findings and operation == "sync":
            console.print(
                f"[yellow][WARN][/yellow] Pre-sync audit reported {len(report.findings)} "
                f"non-blocking finding(s) (High: {report.high_count}, "
                f"Medium: {report.medium_count}, Low: {report.low_count}). "
                "Run agentsync-guard audit for details."
            )

    return check


@app.command()
def pull(
    target: Annotated[
        str,
        typer.Argument(help="Configured target name (e.g. codex) or relative rule file path."),
    ],
    path: Annotated[
        Path,
        typer.Argument(help="Project directory containing agentsync.yaml."),
    ] = Path("."),
    config_file: Annotated[
        Path | None,
        typer.Option("--config", "-c", help="Path to agentsync.yaml."),
    ] = None,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="Preview diff without updating source rules."),
    ] = False,
    force: Annotated[
        bool,
        typer.Option("--force", "-f", help="Replace divergent or modular shared rules."),
    ] = False,
    no_audit: Annotated[
        bool,
        typer.Option("--no-audit", help="Skip the pre-pull privacy audit."),
    ] = False,
    sensitive: Annotated[
        list[str] | None,
        typer.Option("--sensitive", "-s", help="Extra sensitive term to block. Repeatable."),
    ] = None,
    sensitive_file: Annotated[
        Path | None,
        typer.Option("--sensitive-file", help="Path to a local file of sensitive terms."),
    ] = None,
    block_on: Annotated[
        str | None,
        typer.Option("--block-on", help="Override audit.block_sync_on threshold."),
    ] = None,
    show_diff: Annotated[
        bool,
        typer.Option("--show-diff", help="Print unified diff even when applying changes."),
    ] = False,
) -> None:
    """Pull edits from a tool-specific rule file back into ``.agents/rules.md``."""
    console = make_console()
    root = path.resolve()
    try:
        config = load_config(root, config_file, required=True)
        extra_terms: list[str] = list(sensitive or [])
        if sensitive_file is not None:
            extra_terms.extend(load_sensitive_terms_file(sensitive_file))
        threshold = (
            parse_severity_or_none(block_on, "--block-on")
            if block_on is not None
            else config.audit.block_sync_on
        )
    except ConfigError as exc:
        console.print(f"[bold red][ERROR][/bold red] {exc}")
        raise typer.Exit(code=2) from exc

    try:
        result = pull_rules_from_target(
            root,
            config,
            target,
            dry_run=dry_run,
            force=force,
            check=None if no_audit else _privacy_gate(root, config, "pull", threshold, extra_terms),
        )
    except ConfigError as exc:
        console.print(f"[bold red][ERROR][/bold red] {exc}")
        raise typer.Exit(code=2) from exc

    render_sync_results([result], show_diff=dry_run or show_diff)
    if result.status == "conflict":
        console.print(
            "\n[bold red][CONFLICT][/bold red] Source preserved. Review with --dry-run. "
            "Use --force only to replace the complete source."
        )
        raise typer.Exit(code=1)
    if result.status == "pulled":
        console.print("\nNext step: run `agentsync-guard sync` to propagate updates to all tools.")


@app.command()
def sync(
    path: Annotated[
        Path,
        typer.Argument(help="Project directory containing agentsync.yaml."),
    ] = Path("."),
    config_file: Annotated[
        Path | None,
        typer.Option("--config", "-c", help="Path to agentsync.yaml."),
    ] = None,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="Preview diffs without writing target files."),
    ] = False,
    force: Annotated[
        bool,
        typer.Option(
            "--force",
            "-f",
            help="Overwrite unmanaged files or files edited outside agentsync-guard.",
        ),
    ] = False,
    targets: Annotated[
        list[str] | None,
        typer.Option("--target", "-t", help="Sync only selected target(s). Repeatable."),
    ] = None,
    abort_on_conflict: Annotated[
        bool,
        typer.Option("--abort-on-conflict", help="Skip all writes if any selected file conflicts."),
    ] = False,
    no_audit: Annotated[
        bool,
        typer.Option("--no-audit", help="Skip the pre-sync privacy audit."),
    ] = False,
    sensitive: Annotated[
        list[str] | None,
        typer.Option("--sensitive", "-s", help="Extra sensitive term to block. Repeatable."),
    ] = None,
    sensitive_file: Annotated[
        Path | None,
        typer.Option(
            "--sensitive-file",
            help="Path to a local newline-delimited file of sensitive terms.",
        ),
    ] = None,
    block_on: Annotated[
        str | None,
        typer.Option(
            "--block-on",
            help="Override audit.block_sync_on threshold (high | medium | low | none).",
        ),
    ] = None,
    show_diff: Annotated[
        bool,
        typer.Option("--show-diff", help="Print unified diffs for changed files."),
    ] = False,
) -> None:
    """Run privacy guard checks and sync shared rules to all enabled AI tool files."""
    console = make_console()
    root = path.resolve()
    try:
        config = load_config(root, config_file, required=True)
        resolve_safe_relative_path(root, config.source, "source")
        extra_terms: list[str] = list(sensitive or [])
        if sensitive_file is not None:
            extra_terms.extend(load_sensitive_terms_file(sensitive_file))
        threshold = (
            parse_severity_or_none(block_on, "--block-on")
            if block_on is not None
            else config.audit.block_sync_on
        )
    except ConfigError as exc:
        console.print(f"[bold red][ERROR][/bold red] {exc}")
        raise typer.Exit(code=2) from exc

    try:
        results = sync_rules(
            root,
            config,
            dry_run=dry_run,
            force=force,
            only_targets=targets,
            abort_on_conflict=abort_on_conflict,
            include_diff=dry_run or show_diff,
            check=None if no_audit else _privacy_gate(root, config, "sync", threshold, extra_terms),
        )
    except ConfigError as exc:
        console.print(f"[bold red][ERROR][/bold red] {exc}")
        raise typer.Exit(code=2) from exc

    render_sync_results(results, show_diff=dry_run or show_diff)

    has_conflicts = any(item.status == "conflict" for item in results)
    if has_conflicts:
        note = "No files written." if abort_on_conflict or dry_run else "Local edits preserved."
        console.print(
            f"\n[bold red][CONFLICT][/bold red] {note} Review with --dry-run "
            "or pass --force to overwrite."
        )
        raise typer.Exit(code=1)


@app.command()
def audit(
    path: Annotated[
        Path,
        typer.Argument(help="Repository or project directory to audit."),
    ] = Path("."),
    config_file: Annotated[
        Path | None,
        typer.Option("--config", "-c", help="Optional path to agentsync.yaml."),
    ] = None,
    scan_all: Annotated[
        bool,
        typer.Option("--all", help="Scan all repository text files, not just AI rule files."),
    ] = False,
    staged: Annotated[
        bool,
        typer.Option(
            "--staged",
            help="Scan only Git staged added lines and staged sensitive filenames (fast).",
        ),
    ] = False,
    no_history: Annotated[
        bool,
        typer.Option("--no-history", help="Skip scanning git commit metadata and history diffs."),
    ] = False,
    no_gitignore: Annotated[
        bool,
        typer.Option("--no-gitignore", help="Skip .gitignore and tracked-secret-filename checks."),
    ] = False,
    max_commits: Annotated[
        int | None,
        typer.Option(
            "--max-commits",
            help="Limit Git history scan to the most recent N commits.",
        ),
    ] = None,
    sensitive: Annotated[
        list[str] | None,
        typer.Option("--sensitive", "-s", help="Custom sensitive term to flag. Repeatable."),
    ] = None,
    sensitive_file: Annotated[
        Path | None,
        typer.Option(
            "--sensitive-file",
            help="Path to a local newline-delimited file of sensitive terms.",
        ),
    ] = None,
    baseline: Annotated[
        Path | None,
        typer.Option(
            "--baseline",
            help="Ignore accepted finding fingerprints loaded from this baseline JSON file.",
        ),
    ] = None,
    write_baseline_path: Annotated[
        Path | None,
        typer.Option(
            "--write-baseline",
            help="Save current redacted finding fingerprints to a baseline JSON file.",
        ),
    ] = None,
    fail_on: Annotated[
        str,
        typer.Option(
            "--fail-on",
            help="Exit with code 1 when findings reach this severity (high | medium | low | none).",
        ),
    ] = "high",
    strict: Annotated[
        bool,
        typer.Option(
            "--strict",
            help="Exit with code 1 on any finding (equivalent to --fail-on low).",
        ),
    ] = False,
    as_json: Annotated[
        bool,
        typer.Option("--json", help="Emit machine-readable JSON report."),
    ] = False,
    as_sarif: Annotated[
        bool,
        typer.Option("--sarif", help="Emit SARIF 2.1.0 JSON for GitHub Code Scanning."),
    ] = False,
    html_output: Annotated[
        Path | None,
        typer.Option("--html", help="Export a self-contained offline HTML report to this path."),
    ] = None,
    github_summary: Annotated[
        bool,
        typer.Option(
            "--github-summary",
            help="Append a Markdown summary table to GITHUB_STEP_SUMMARY when set.",
        ),
    ] = False,
    badge_output: Annotated[
        Path | None,
        typer.Option("--badge", help="Write a flat SVG privacy status badge to this path."),
    ] = None,
) -> None:
    """Scan rule files, staged diffs, git history, emails, paths, and .gitignore."""
    console = make_console()
    if as_json and as_sarif:
        console.print("[bold red][ERROR][/bold red] Choose either --json or --sarif, not both.")
        raise typer.Exit(code=2)

    root = path.resolve()
    try:
        config = load_config(root, config_file, required=False)
        extra_terms: list[str] = list(sensitive or [])
        if sensitive_file is not None:
            extra_terms.extend(load_sensitive_terms_file(sensitive_file))
        baseline_fps = load_baseline(baseline) if baseline is not None else None
        threshold: Severity | None = (
            Severity.LOW if strict else parse_severity_or_none(fail_on, "--fail-on")
        )
        if staged:
            report = run_staged_audit(
                root,
                config,
                extra_sensitive_terms=extra_terms,
                baseline_fingerprints=baseline_fps,
            )
        else:
            report = run_audit(
                root,
                config,
                scan_all=scan_all,
                scan_history=False if no_history else None,
                check_gitignore=False if no_gitignore else None,
                extra_sensitive_terms=extra_terms,
                max_commits=max_commits,
                baseline_fingerprints=baseline_fps,
            )
    except ConfigError as exc:
        console.print(f"[bold red][ERROR][/bold red] {exc}")
        raise typer.Exit(code=2) from exc

    if write_baseline_path is not None:
        count = write_baseline(report, write_baseline_path)
        if not as_json and not as_sarif:
            console.print(
                f"[green][OK][/green] Wrote {count} baseline fingerprint(s) to "
                f"{write_baseline_path}"
            )
        return

    if html_output is not None:
        write_html_report(report, html_output)
        if not as_json and not as_sarif:
            console.print(f"[green][OK][/green] HTML report written to {html_output}")

    if badge_output is not None:
        write_badge_svg(report, badge_output)
        if not as_json and not as_sarif:
            console.print(f"[green][OK][/green] SVG badge written to {badge_output}")

    if github_summary:
        summary_target = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
        if summary_target:
            append_markdown_summary(report, Path(summary_target))

    if as_sarif:
        sys.stdout.write(render_sarif_json(report))
    else:
        render_audit_report(report, as_json=as_json)

    if report.exceeds_threshold(threshold):
        raise typer.Exit(code=1)


@app.command()
def web(
    path: Annotated[Path, typer.Argument(help="Initialized project directory.")] = Path("."),
    port: Annotated[
        int, typer.Option("--port", min=0, max=65535, help="Loopback port (0 selects a free port).")
    ] = 0,
    no_open: Annotated[
        bool, typer.Option("--no-open", help="Print the URL without opening it.")
    ] = False,
    demo: Annotated[bool, typer.Option("--demo", help="Use a temporary sample workspace.")] = False,
) -> None:
    """Open the local web dashboard for editing, reviewing and syncing rules."""
    from agentsync_guard.web import serve

    try:
        serve(path.resolve(), port=port, open_browser=not no_open, demo=demo)
    except (ConfigError, OSError) as exc:
        typer.echo(f"[ERROR] {exc}", err=True)
        raise typer.Exit(code=2) from exc


@app.command()
def doctor(
    path: Annotated[
        Path,
        typer.Argument(help="Project directory to inspect."),
    ] = Path("."),
    config_file: Annotated[
        Path | None,
        typer.Option("--config", "-c", help="Optional path to agentsync.yaml."),
    ] = None,
    scan_all: Annotated[
        bool,
        typer.Option("--all", help="Scan all repository text files in the privacy check."),
    ] = False,
    no_history: Annotated[
        bool,
        typer.Option("--no-history", help="Skip Git history scanning."),
    ] = False,
    max_commits: Annotated[
        int | None,
        typer.Option("--max-commits", help="Limit Git history scan to the most recent N commits."),
    ] = None,
    sensitive: Annotated[
        list[str] | None,
        typer.Option("--sensitive", "-s", help="Custom sensitive term to flag. Repeatable."),
    ] = None,
    strict: Annotated[
        bool,
        typer.Option("--strict", help="Exit with code 1 on warnings as well as failures."),
    ] = False,
    as_json: Annotated[
        bool,
        typer.Option("--json", help="Emit machine-readable JSON doctor report."),
    ] = False,
) -> None:
    """Run a unified health check across git email, rule sync, hook, privacy, and MCP configs."""
    console = make_console()
    try:
        report = run_doctor(
            path.resolve(),
            config_file=config_file,
            scan_all=scan_all,
            scan_history=not no_history,
            max_commits=max_commits,
            extra_sensitive_terms=list(sensitive or []),
        )
    except ConfigError as exc:
        console.print(f"[bold red][ERROR][/bold red] {exc}")
        raise typer.Exit(code=2) from exc

    render_doctor_report(report, as_json=as_json)
    if report.fail_count > 0 or (strict and report.warn_count > 0):
        raise typer.Exit(code=1)


@app.command()
def watch(
    path: Annotated[
        Path,
        typer.Argument(help="Project directory containing agentsync.yaml."),
    ] = Path("."),
    config_file: Annotated[
        Path | None,
        typer.Option("--config", "-c", help="Path to agentsync.yaml."),
    ] = None,
    interval: Annotated[
        float,
        typer.Option("--interval", help="Polling interval in seconds."),
    ] = 0.75,
    no_audit: Annotated[
        bool,
        typer.Option("--no-audit", help="Skip pre-sync privacy checks during watch cycles."),
    ] = False,
    force: Annotated[
        bool,
        typer.Option("--force", "-f", help="Overwrite unmanaged or manually edited target files."),
    ] = False,
    abort_on_conflict: Annotated[
        bool,
        typer.Option("--abort-on-conflict", help="Skip a sync cycle if any target conflicts."),
    ] = False,
) -> None:
    """Watch rule source files and auto-run privacy-gated sync when they change."""
    console = make_console()
    root = path.resolve()
    try:
        if abort_on_conflict and force:
            raise ConfigError("Choose either --abort-on-conflict or --force.")
        load_config(root, config_file, required=True)
    except ConfigError as exc:
        console.print(f"[bold red][ERROR][/bold red] {exc}")
        raise typer.Exit(code=2) from exc

    def _load() -> AppConfig:
        return load_config(root, config_file, required=True)

    def _on_change(cfg: AppConfig, changed_files: list[str]) -> None:
        console.print(f"\n[cyan][CHANGE][/cyan] Detected edits in: {', '.join(changed_files)}")
        check = None if no_audit else _privacy_gate(root, cfg, "watch", cfg.audit.block_sync_on)
        try:
            results = sync_rules(
                root,
                cfg,
                force=force,
                check=check,
                include_diff=False,
                abort_on_conflict=abort_on_conflict,
            )
        except typer.Exit:
            # A blocked save must not stop the watcher.
            return
        except ConfigError as exc:
            console.print(f"[bold red][ERROR][/bold red] {exc}")
            return
        render_sync_results(results, show_diff=False)

    console.print(
        f"[green][WATCH][/green] Watching rules in {root} (interval {interval:.2f}s). "
        "Press Ctrl+C to stop."
    )
    watch_loop(root, _load, _on_change, interval=interval)


@app.command()
def sanitize(
    path: Annotated[
        Path,
        typer.Argument(help="Project directory to sanitize."),
    ] = Path("."),
    config_file: Annotated[
        Path | None,
        typer.Option("--config", "-c", help="Optional path to agentsync.yaml."),
    ] = None,
    scan_all: Annotated[
        bool,
        typer.Option("--all", help="Sanitize all repository text files, not just AI rule files."),
    ] = False,
    apply_changes: Annotated[
        bool,
        typer.Option("--apply", help="Write replacements to disk (defaults to dry-run preview)."),
    ] = False,
    sensitive: Annotated[
        list[str] | None,
        typer.Option("--sensitive", "-s", help="Custom sensitive term to redact. Repeatable."),
    ] = None,
    sensitive_file: Annotated[
        Path | None,
        typer.Option("--sensitive-file", help="Path to a local file of sensitive terms."),
    ] = None,
    user_placeholder: Annotated[
        str,
        typer.Option("--user-placeholder", help="Replacement for local home directory usernames."),
    ] = "<user>",
    replacement: Annotated[
        str,
        typer.Option("--replacement", help="Replacement string for custom sensitive terms."),
    ] = "[REDACTED]",
    no_paths: Annotated[
        bool,
        typer.Option("--no-paths", help="Do not replace local home directory paths."),
    ] = False,
) -> None:
    """Preview (or apply) safe redaction of local paths and custom terms in working files."""
    console = make_console()
    root = path.resolve()
    try:
        config = load_config(root, config_file, required=False)
        extra_terms: list[str] = list(sensitive or [])
        if sensitive_file is not None:
            extra_terms.extend(load_sensitive_terms_file(sensitive_file))
    except ConfigError as exc:
        console.print(f"[bold red][ERROR][/bold red] {exc}")
        raise typer.Exit(code=2) from exc

    results = sanitize_workspace(
        root,
        config,
        scan_all=scan_all,
        apply=apply_changes,
        extra_sensitive_terms=extra_terms,
        user_placeholder=user_placeholder,
        term_replacement=replacement,
        sanitize_paths=not no_paths,
    )
    if not results:
        console.print("[green][OK][/green] Nothing to sanitize.")
        return

    from rich.syntax import Syntax

    total = sum(item.replacements for item in results)
    mode_tag = "[green][APPLIED][/green]" if apply_changes else "[cyan][DRY-RUN][/cyan]"
    console.print(
        f"{mode_tag} {total} replacement(s) across {len(results)} file(s)."
    )
    for item in results:
        console.print(f"\n[bold]{item.path}[/bold] ({item.replacements} replacement(s)):")
        console.print(Syntax(item.diff, "diff", word_wrap=True))
    if not apply_changes:
        console.print("\nRe-run with --apply to write these changes to disk.")


@app.command("clean-plan")
def clean_plan(
    path: Annotated[
        Path,
        typer.Argument(help="Repository or project directory to analyze."),
    ] = Path("."),
    config_file: Annotated[
        Path | None,
        typer.Option("--config", "-c", help="Optional path to agentsync.yaml."),
    ] = None,
    scan_all: Annotated[
        bool,
        typer.Option("--all", help="Scan all repository text files."),
    ] = True,
    max_commits: Annotated[
        int | None,
        typer.Option("--max-commits", help="Limit Git history scan to the most recent N commits."),
    ] = None,
    sensitive: Annotated[
        list[str] | None,
        typer.Option("--sensitive", "-s", help="Custom sensitive term to flag. Repeatable."),
    ] = None,
    sensitive_file: Annotated[
        Path | None,
        typer.Option("--sensitive-file", help="Path to a local file of sensitive terms."),
    ] = None,
    noreply_email: Annotated[
        str | None,
        typer.Option(
            "--noreply-email",
            help="Target GitHub noreply email to populate in the mailmap template.",
        ),
    ] = None,
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="Write the Markdown cleanup plan to a file."),
    ] = None,
    apply_gitignore_fix: Annotated[
        bool,
        typer.Option(
            "--fix-gitignore",
            help="Safely append missing sensitive file patterns to .gitignore.",
        ),
    ] = False,
) -> None:
    """Generate copy-pasteable cleanup commands without rewriting Git history."""
    console = make_console()
    root = path.resolve()
    try:
        config = load_config(root, config_file, required=False)
        extra_terms: list[str] = list(sensitive or [])
        if sensitive_file is not None:
            extra_terms.extend(load_sensitive_terms_file(sensitive_file))
        report = run_audit(
            root,
            config,
            scan_all=scan_all,
            max_commits=max_commits,
            extra_sensitive_terms=extra_terms,
        )
    except ConfigError as exc:
        console.print(f"[bold red][ERROR][/bold red] {exc}")
        raise typer.Exit(code=2) from exc

    if apply_gitignore_fix:
        added = fix_gitignore(root, config.audit.extra_gitignore_patterns)
        if added:
            console.print(
                f"[green][OK][/green] Added {len(added)} pattern(s) to .gitignore: "
                f"{', '.join(added)}"
            )
        else:
            console.print("[dim][OK][/dim] .gitignore already covers all checked patterns.")

    plan_md = build_clean_plan(
        report,
        noreply_email=noreply_email,
        extra_gitignore_patterns=config.audit.extra_gitignore_patterns,
    )
    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(plan_md)
        console.print(f"[green][OK][/green] Cleanup plan written to {output}")
    else:
        sys.stdout.write(plan_md)


@app.command("mcp-audit")
def mcp_audit(
    path: Annotated[
        Path,
        typer.Argument(help="Project directory containing MCP config files."),
    ] = Path("."),
    config_file: Annotated[
        Path | None,
        typer.Option("--config", "-c", help="Optional path to agentsync.yaml."),
    ] = None,
    files: Annotated[
        list[Path] | None,
        typer.Option("--file", "-f", help="Explicit MCP JSON config file to check. Repeatable."),
    ] = None,
    no_commands: Annotated[
        bool,
        typer.Option("--no-commands", help="Skip checking whether MCP command binaries exist."),
    ] = False,
    sensitive: Annotated[
        list[str] | None,
        typer.Option("--sensitive", "-s", help="Custom sensitive term to flag. Repeatable."),
    ] = None,
    fail_on: Annotated[
        str,
        typer.Option("--fail-on", help="Exit with code 1 at or above this severity."),
    ] = "high",
    strict: Annotated[
        bool,
        typer.Option("--strict", help="Exit with code 1 on any finding."),
    ] = False,
    as_json: Annotated[
        bool,
        typer.Option("--json", help="Emit machine-readable JSON report."),
    ] = False,
    as_sarif: Annotated[
        bool,
        typer.Option("--sarif", help="Emit SARIF 2.1.0 JSON report."),
    ] = False,
) -> None:
    """Validate local MCP JSON configs for syntax errors, missing binaries, and secrets."""
    console = make_console()
    if as_json and as_sarif:
        console.print("[bold red][ERROR][/bold red] Choose either --json or --sarif, not both.")
        raise typer.Exit(code=2)

    root = path.resolve()
    try:
        config = load_config(root, config_file, required=False)
        threshold: Severity | None = (
            Severity.LOW if strict else parse_severity_or_none(fail_on, "--fail-on")
        )
    except ConfigError as exc:
        console.print(f"[bold red][ERROR][/bold red] {exc}")
        raise typer.Exit(code=2) from exc

    report = run_mcp_audit(
        root,
        config,
        explicit_files=files,
        extra_sensitive_terms=list(sensitive or []),
        check_commands=not no_commands,
    )
    if not report.scanned_files and not report.errors:
        if as_sarif:
            sys.stdout.write(render_sarif_json(report))
        elif as_json:
            render_audit_report(report, as_json=True)
        else:
            console.print(
                "[dim][OK][/dim] No MCP configuration files found in project root "
                "(pass --file to check a specific path)."
            )
        return

    if as_sarif:
        sys.stdout.write(render_sarif_json(report))
    else:
        render_audit_report(report, as_json=as_json)

    if report.exceeds_threshold(threshold):
        raise typer.Exit(code=1)


@hook_app.command("install")
def hook_install(
    path: Annotated[
        Path,
        typer.Argument(help="Git repository directory."),
    ] = Path("."),
    force: Annotated[
        bool,
        typer.Option("--force", "-f", help="Replace an existing custom pre-commit hook."),
    ] = False,
    scan_all: Annotated[
        bool,
        typer.Option("--all", help="Scan all repository text files instead of only staged diffs."),
    ] = False,
    strict: Annotated[
        bool,
        typer.Option("--strict", help="Run the hook with --strict."),
    ] = False,
    with_history: Annotated[
        bool,
        typer.Option("--with-history", help="Also scan Git history inside the pre-commit hook."),
    ] = False,
) -> None:
    """Install a managed Git ``pre-commit`` hook (defaults to fast ``--staged`` mode)."""
    console = make_console()
    use_staged = not scan_all and not with_history
    try:
        result = install_hook(
            path.resolve(),
            force=force,
            staged=use_staged,
            scan_all=scan_all,
            strict=strict,
            no_history=not with_history,
        )
    except HookError as exc:
        console.print(f"[bold red][ERROR][/bold red] {exc}")
        raise typer.Exit(code=2) from exc

    if result.status == "refused":
        console.print(f"[bold red][CONFLICT][/bold red] {result.message}")
        console.print(f"Hook path: {result.hook_path}")
        raise typer.Exit(code=1)
    console.print(f"[green][OK][/green] {result.message}")
    console.print(f"Hook path: {result.hook_path}")


@hook_app.command("uninstall")
def hook_uninstall(
    path: Annotated[
        Path,
        typer.Argument(help="Git repository directory."),
    ] = Path("."),
    force: Annotated[
        bool,
        typer.Option("--force", "-f", help="Remove even if not managed by agentsync-guard."),
    ] = False,
) -> None:
    """Remove the managed Git ``pre-commit`` hook."""
    console = make_console()
    try:
        result = uninstall_hook(path.resolve(), force=force)
    except HookError as exc:
        console.print(f"[bold red][ERROR][/bold red] {exc}")
        raise typer.Exit(code=2) from exc

    if result.status == "refused":
        console.print(f"[bold red][CONFLICT][/bold red] {result.message}")
        raise typer.Exit(code=1)
    console.print(f"[green][OK][/green] {result.message}")


@hook_app.command("status")
def hook_status_cmd(
    path: Annotated[
        Path,
        typer.Argument(help="Git repository directory."),
    ] = Path("."),
) -> None:
    """Show whether the managed ``pre-commit`` hook is installed."""
    console = make_console()
    try:
        result = hook_status(path.resolve())
    except HookError as exc:
        console.print(f"[bold red][ERROR][/bold red] {exc}")
        raise typer.Exit(code=2) from exc

    tag = {
        "managed": "[green][MANAGED][/green]",
        "unmanaged": "[yellow][UNMANAGED][/yellow]",
        "absent": "[dim][ABSENT][/dim]",
    }[result.status]
    console.print(f"{tag} {result.message}")
    console.print(f"Hook path: {result.hook_path}")
    if result.status != "managed":
        raise typer.Exit(code=1)
