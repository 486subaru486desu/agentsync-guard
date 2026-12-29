"""Typer CLI entry point for ``agentsync-guard``."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from agentsync_guard import __version__
from agentsync_guard.audit import load_sensitive_terms_file, run_audit
from agentsync_guard.config import (
    BUILTIN_PRESETS,
    DEFAULT_CONFIG_NAME,
    ConfigError,
    load_config,
    parse_severity_or_none,
    resolve_safe_relative_path,
)
from agentsync_guard.hooks import HookError, hook_status, install_hook, uninstall_hook
from agentsync_guard.models import Severity
from agentsync_guard.reporter import make_console, render_audit_report, render_sync_results
from agentsync_guard.rules import inspect_status, strip_managed_and_frontmatter, sync_rules
from agentsync_guard.templates import DEFAULT_RULES_MD, build_config_yaml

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
) -> None:
    """Create ``agentsync.yaml`` and starter (or imported) ``.agents/rules.md``."""
    console = make_console()
    root = path.resolve()
    if not root.exists():
        root.mkdir(parents=True, exist_ok=True)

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

    rules_content = DEFAULT_RULES_MD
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
) -> None:
    """Inspect drift across generated rule files without modifying anything."""
    console = make_console()
    root = path.resolve()
    try:
        config = load_config(root, config_file, required=True)
        results = inspect_status(root, config, only_targets=targets)
    except ConfigError as exc:
        console.print(f"[bold red][ERROR][/bold red] {exc}")
        raise typer.Exit(code=2) from exc

    render_sync_results(results, show_diff=show_diff)
    drifted = any(item.status not in ("in-sync", "skipped") for item in results)
    if drifted:
        raise typer.Exit(code=1)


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
        report = run_audit(
            root,
            config,
            scan_all=scan_all,
            scan_history=False if no_history else None,
            check_gitignore=False if no_gitignore else None,
            extra_sensitive_terms=extra_terms,
            max_commits=max_commits,
        )
    except ConfigError as exc:
        console.print(f"[bold red][ERROR][/bold red] {exc}")
        raise typer.Exit(code=2) from exc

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
        typer.Option("--all", help="Scan all repository text files in the hook."),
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
    """Install a managed Git ``pre-commit`` hook running ``agentsync-guard audit``."""
    console = make_console()
    try:
        result = install_hook(
            path.resolve(),
            force=force,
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
