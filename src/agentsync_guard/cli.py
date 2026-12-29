"""Typer CLI entry point for ``agentsync-guard``."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from agentsync_guard import __version__
from agentsync_guard.audit import load_sensitive_terms_file, run_audit
from agentsync_guard.config import (
    DEFAULT_CONFIG_NAME,
    ConfigError,
    load_config,
    parse_severity_or_none,
    resolve_safe_relative_path,
)
from agentsync_guard.models import Severity
from agentsync_guard.reporter import make_console, render_audit_report, render_sync_results
from agentsync_guard.rules import sync_rules
from agentsync_guard.templates import DEFAULT_CONFIG_YAML, DEFAULT_RULES_MD

app = typer.Typer(
    name="agentsync-guard",
    help=(
        "Sync AI coding assistant rules across Codex, Gemini CLI, Claude Code, and Cursor "
        "with built-in privacy auditing."
    ),
    no_args_is_help=True,
    add_completion=False,
)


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
def init(
    path: Annotated[
        Path,
        typer.Argument(help="Target project directory to initialize."),
    ] = Path("."),
    force: Annotated[
        bool,
        typer.Option("--force", "-f", help="Overwrite existing config and starter rule files."),
    ] = False,
) -> None:
    """Create ``agentsync.yaml`` and starter ``.agents/rules.md``."""
    console = make_console()
    root = path.resolve()
    if not root.exists():
        root.mkdir(parents=True, exist_ok=True)

    config_path = root / DEFAULT_CONFIG_NAME
    source_path = root / ".agents" / "rules.md"

    created: list[str] = []
    skipped: list[str] = []

    for dest, content, label in (
        (config_path, DEFAULT_CONFIG_YAML, DEFAULT_CONFIG_NAME),
        (source_path, DEFAULT_RULES_MD, ".agents/rules.md"),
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
    if skipped:
        console.print(
            f"[yellow][SKIP][/yellow] Already exists (use --force to overwrite): "
            f"{', '.join(skipped)}"
        )

    console.print("\nNext steps:")
    console.print("  1. Edit .agents/rules.md with your shared AI coding rules.")
    console.print("  2. Preview changes: agentsync-guard sync --dry-run")
    console.print("  3. Run privacy audit: agentsync-guard audit --all")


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
        # Validate source path early for clearer error reporting.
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

    if not no_audit:
        report = run_audit(
            root,
            config,
            scan_all=False,
            extra_sensitive_terms=extra_terms,
        )
        if report.exceeds_threshold(threshold):
            console.print(
                f"[bold red][BLOCKED][/bold red] Pre-sync privacy audit found issue(s) at or above "
                f"'{threshold.value if threshold else 'none'}' severity."
            )
            render_audit_report(report, as_json=False)
            console.print(
                "\nSync aborted. Fix the issues above (or pass --no-audit to override explicitly)."
            )
            raise typer.Exit(code=1)
        if report.findings:
            console.print(
                f"[yellow][WARN][/yellow] Pre-sync audit reported {len(report.findings)} "
                f"non-blocking finding(s) (High: {report.high_count}, "
                f"Medium: {report.medium_count}, Low: {report.low_count}). "
                "Run `agentsync-guard audit` for details."
            )

    try:
        results = sync_rules(
            root,
            config,
            dry_run=dry_run,
            force=force,
            only_targets=targets,
        )
    except ConfigError as exc:
        console.print(f"[bold red][ERROR][/bold red] {exc}")
        raise typer.Exit(code=2) from exc

    render_sync_results(results, show_diff=dry_run or show_diff)

    has_conflicts = any(item.status == "conflict" for item in results)
    if has_conflicts:
        console.print(
            "\n[bold red][CONFLICT][/bold red] One or more target files were skipped to preserve "
            "local edits. Review the diff above or pass --force."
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
    no_history: Annotated[
        bool,
        typer.Option("--no-history", help="Skip scanning git commit metadata and history diffs."),
    ] = False,
    no_gitignore: Annotated[
        bool,
        typer.Option("--no-gitignore", help="Skip .gitignore and tracked-secret-filename checks."),
    ] = False,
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
) -> None:
    """Scan rule files, git history, emails, local paths, and .gitignore before publishing."""
    console = make_console()
    root = path.resolve()
    try:
        config = load_config(root, config_file, required=False)
        extra_terms: list[str] = list(sensitive or [])
        if sensitive_file is not None:
            extra_terms.extend(load_sensitive_terms_file(sensitive_file))
        threshold: Severity | None = (
            Severity.LOW if strict else parse_severity_or_none(fail_on, "--fail-on")
        )
    except ConfigError as exc:
        console.print(f"[bold red][ERROR][/bold red] {exc}")
        raise typer.Exit(code=2) from exc

    report = run_audit(
        root,
        config,
        scan_all=scan_all,
        scan_history=False if no_history else None,
        check_gitignore=False if no_gitignore else None,
        extra_sensitive_terms=extra_terms,
    )
    render_audit_report(report, as_json=as_json)

    if report.exceeds_threshold(threshold):
        raise typer.Exit(code=1)
