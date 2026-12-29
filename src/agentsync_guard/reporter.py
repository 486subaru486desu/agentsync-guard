"""Terminal (Rich, Windows-safe) and JSON output renderers."""

from __future__ import annotations

import json
import sys
from typing import TextIO

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.syntax import Syntax
from rich.table import Table
from rich.text import Text

from agentsync_guard.models import AuditReport, Severity, SyncResult


def make_console(stream: TextIO | None = None) -> Console:
    """Create a Rich console that remains safe on Windows CP936/GBK terminals."""
    target_stream = stream if stream is not None else sys.stdout
    return Console(file=target_stream, safe_box=True)


def _severity_badge(severity: Severity) -> Text:
    style_map = {
        Severity.HIGH: "bold red",
        Severity.MEDIUM: "bold yellow",
        Severity.LOW: "cyan",
    }
    return Text(severity.value.upper(), style=style_map[severity])


def render_audit_report(
    report: AuditReport,
    *,
    as_json: bool = False,
    stream: TextIO | None = None,
) -> None:
    """Render an ``AuditReport`` as JSON or a formatted Rich table."""
    target_stream = stream if stream is not None else sys.stdout
    if as_json:
        target_stream.write(json.dumps(report.to_dict(), indent=2, ensure_ascii=False) + "\n")
        return

    console = make_console(target_stream)
    verdict_style = {
        "PASS": "bold green",
        "WARN": "bold yellow",
        "FAIL": "bold red",
    }[report.verdict]
    verdict_note = {
        "PASS": "Ready to share publicly based on current checks.",
        "WARN": "Review warnings below before making this repository public.",
        "FAIL": "Do NOT publish or sync yet - high-severity issues were found.",
    }[report.verdict]

    header_lines = [
        f"Verdict: [{verdict_style}]{report.verdict}[/{verdict_style}] - {verdict_note}",
        (
            f"Scanned: {len(report.scanned_files)} file(s), "
            f"{report.scanned_commits} commit(s) | "
            f"High: {report.high_count}, Medium: {report.medium_count}, Low: {report.low_count}"
        ),
    ]
    if report.suppressed_count:
        header_lines.append(f"Suppressed (baseline): {report.suppressed_count}")
    header_lines.append(f"Root: {report.root}")
    border_style = {
        "PASS": "green",
        "WARN": "yellow",
        "FAIL": "red",
    }[report.verdict]
    console.print(
        Panel(
            "\n".join(header_lines),
            title="agentsync-guard audit",
            border_style=border_style,
            box=box.ASCII,
        )
    )

    if report.errors:
        for err in report.errors:
            console.print(f"[yellow][NOTE][/yellow] {err}")

    if report.findings:
        table = Table(box=box.ASCII, show_header=True, header_style="bold")
        table.add_column("Severity", no_wrap=True)
        table.add_column("Category", no_wrap=True)
        table.add_column("Rule", no_wrap=True)
        table.add_column("Location")
        table.add_column("Match")

        for item in report.findings:
            table.add_row(
                _severity_badge(item.severity),
                item.category,
                item.rule,
                item.location,
                item.excerpt,
            )
        console.print(table)

    if report.suggestions:
        console.print("\n[bold]Recommended next steps:[/bold]")
        for step in report.suggestions:
            console.print(f"  - {step}")


def render_sync_results(
    results: list[SyncResult],
    *,
    show_diff: bool = False,
    stream: TextIO | None = None,
) -> None:
    """Render target sync outcomes and optional unified diffs."""
    console = make_console(stream)
    status_style = {
        "created": "green",
        "updated": "green",
        "pulled": "green",
        "in-sync": "green",
        "unchanged": "dim",
        "skipped": "dim",
        "dry-run": "cyan",
        "outdated": "yellow",
        "missing": "yellow",
        "unmanaged": "bold red",
        "modified": "bold red",
        "conflict": "bold red",
    }

    table = Table(box=box.ASCII, show_header=True, header_style="bold")
    table.add_column("Target", no_wrap=True)
    table.add_column("Path")
    table.add_column("Status", no_wrap=True)
    table.add_column("Details")

    for item in results:
        style = status_style.get(item.status, "")
        label = f"[{item.status.upper()}]"
        table.add_row(
            item.name,
            item.path,
            Text(label, style=style),
            item.message,
        )
    console.print(table)

    if show_diff:
        for item in results:
            if not item.diff:
                continue
            console.print(f"\n[bold]Diff for {item.name} ({item.path}):[/bold]")
            console.print(Syntax(item.diff, "diff", word_wrap=True))
