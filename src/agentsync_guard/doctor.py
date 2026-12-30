"""Unified workspace health check (``agentsync-guard doctor``)."""

from __future__ import annotations

import json
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, TextIO

from rich import box
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from agentsync_guard.audit import _is_safe_email, run_audit
from agentsync_guard.config import ConfigError, load_config
from agentsync_guard.git_utils import get_git_config_value, git_available, is_git_repo
from agentsync_guard.hooks import HookError, hook_status
from agentsync_guard.mcp_audit import run_mcp_audit
from agentsync_guard.reporter import make_console
from agentsync_guard.rules import inspect_status


@dataclass(frozen=True)
class DoctorCheck:
    """One row inside the doctor summary report."""

    area: str
    status: str  # PASS, WARN, FAIL, INFO
    summary: str
    hint: str = ""


@dataclass
class DoctorReport:
    """Aggregated workspace health snapshot."""

    root: str
    checks: list[DoctorCheck] = field(default_factory=list)

    @property
    def fail_count(self) -> int:
        return sum(1 for item in self.checks if item.status == "FAIL")

    @property
    def warn_count(self) -> int:
        return sum(1 for item in self.checks if item.status == "WARN")

    @property
    def verdict(self) -> str:
        if self.fail_count > 0:
            return "FAIL"
        if self.warn_count > 0:
            return "WARN"
        return "PASS"

    def to_dict(self) -> dict[str, Any]:
        return {
            "root": self.root,
            "verdict": self.verdict,
            "summary": {
                "fail": self.fail_count,
                "warn": self.warn_count,
                "total": len(self.checks),
            },
            "checks": [asdict(item) for item in self.checks],
        }


def run_doctor(
    root: Path,
    *,
    config_file: Path | None = None,
    scan_all: bool = False,
    scan_history: bool = True,
    max_commits: int | None = None,
    extra_sensitive_terms: list[str] | None = None,
) -> DoctorReport:
    """Run environment, rule drift, hook, privacy, and MCP health checks."""
    root_resolved = root.resolve()
    report = DoctorReport(root=str(root_resolved))

    # 1. Git & email check
    has_git = git_available()
    in_repo = has_git and is_git_repo(root_resolved)
    if not has_git:
        report.checks.append(
            DoctorCheck(
                area="git",
                status="WARN",
                summary="git executable not found in PATH.",
                hint="Install Git to enable history audits, --staged mode, and hooks.",
            )
        )
    elif not in_repo:
        report.checks.append(
            DoctorCheck(
                area="git",
                status="INFO",
                summary="Directory is not a Git repository.",
                hint="Run `git init` to track rules and install pre-commit hooks.",
            )
        )
    else:
        email = get_git_config_value(root_resolved, "user.email")
        if not email:
            report.checks.append(
                DoctorCheck(
                    area="git-email",
                    status="INFO",
                    summary="No git user.email configured in this repository.",
                    hint="Set a GitHub noreply address before committing publicly.",
                )
            )
        else:
            try:
                cfg_for_email = load_config(root_resolved, config_file, required=False)
                allowed_emails = cfg_for_email.audit.allowed_emails
            except ConfigError:
                allowed_emails = []
            if _is_safe_email(email, allowed_emails):
                report.checks.append(
                    DoctorCheck(
                        area="git-email",
                        status="PASS",
                        summary=f"Safe commit email configured ({email}).",
                    )
                )
            else:
                report.checks.append(
                    DoctorCheck(
                        area="git-email",
                        status="WARN",
                        summary=f"Non-noreply commit email configured ({email}).",
                        hint="Switch to <id>+<user>@users.noreply.github.com if keeping private.",
                    )
                )

    # 2. Config & rule sync drift check
    config = None
    try:
        config = load_config(root_resolved, config_file, required=True)
        statuses = inspect_status(root_resolved, config, include_diff=False)
    except ConfigError as exc:
        if "No agentsync.yaml found" in str(exc):
            report.checks.append(
                DoctorCheck(
                    area="rules-config",
                    status="INFO",
                    summary="No agentsync.yaml found (standalone audit mode).",
                    hint="Run `agentsync-guard init` to manage multi-tool rule syncing.",
                )
            )
            config = load_config(root_resolved, required=False)
        else:
            report.checks.append(
                DoctorCheck(
                    area="rules-config" if config is None else "rules-sync",
                    status="FAIL",
                    summary=str(exc),
                    hint="Check agentsync.yaml, source rules and target paths.",
                )
            )
            return report
    else:
        drifted = [item for item in statuses if item.status not in ("in-sync", "skipped")]
        if not drifted:
            report.checks.append(
                DoctorCheck(
                    area="rules-sync",
                    status="PASS",
                    summary=f"All {len(statuses)} configured rule target(s) are in sync.",
                )
            )
        else:
            details = ", ".join(f"{item.name}:{item.status}" for item in drifted)
            report.checks.append(
                DoctorCheck(
                    area="rules-sync",
                    status="WARN",
                    summary=f"{len(drifted)} target(s) drifted ({details}).",
                    hint="Run `agentsync-guard status --show-diff` or `sync`.",
                )
            )

    # 3. Git pre-commit hook check
    if in_repo:
        try:
            hk = hook_status(root_resolved)
            if hk.status == "managed":
                report.checks.append(
                    DoctorCheck(
                        area="pre-commit-hook",
                        status="PASS",
                        summary="Managed pre-commit privacy hook is installed.",
                    )
                )
            elif hk.status == "unmanaged":
                report.checks.append(
                    DoctorCheck(
                        area="pre-commit-hook",
                        status="INFO",
                        summary="Custom unmanaged pre-commit hook detected.",
                        hint="Keep it or replace carefully with `hook install --force`.",
                    )
                )
            else:
                report.checks.append(
                    DoctorCheck(
                        area="pre-commit-hook",
                        status="WARN",
                        summary="No pre-commit privacy hook installed.",
                        hint="Run `agentsync-guard hook install` for fast staged checks.",
                    )
                )
        except HookError as exc:
            report.checks.append(
                DoctorCheck(
                    area="pre-commit-hook",
                    status="WARN",
                    summary=str(exc),
                )
            )

    # 4. Privacy audit check
    audit_report = run_audit(
        root_resolved,
        config,
        scan_all=scan_all,
        scan_history=scan_history,
        extra_sensitive_terms=extra_sensitive_terms,
        max_commits=max_commits,
    )
    audit_status = {"PASS": "PASS", "WARN": "WARN", "FAIL": "FAIL"}[audit_report.verdict]
    report.checks.append(
        DoctorCheck(
            area="privacy-audit",
            status=audit_status,
            summary=(
                f"{len(audit_report.scanned_files)} file(s), "
                f"{audit_report.scanned_commits} commit(s) | "
                f"High: {audit_report.high_count}, Medium: {audit_report.medium_count}, "
                f"Low: {audit_report.low_count}"
            ),
            hint=(
                "Run `agentsync-guard audit --all` or `clean-plan` for remediation."
                if audit_report.findings
                else ""
            ),
        )
    )

    # 5. MCP config health check
    mcp_report = run_mcp_audit(
        root_resolved,
        config,
        extra_sensitive_terms=extra_sensitive_terms,
    )
    if not mcp_report.scanned_files:
        report.checks.append(
            DoctorCheck(
                area="mcp-config",
                status="INFO",
                summary="No project MCP config JSON files found.",
            )
        )
    else:
        mcp_status = {"PASS": "PASS", "WARN": "WARN", "FAIL": "FAIL"}[mcp_report.verdict]
        report.checks.append(
            DoctorCheck(
                area="mcp-config",
                status=mcp_status,
                summary=(
                    f"{len(mcp_report.scanned_files)} MCP file(s) | "
                    f"High: {mcp_report.high_count}, Medium: {mcp_report.medium_count}, "
                    f"Low: {mcp_report.low_count}"
                ),
                hint=(
                    "Run `agentsync-guard mcp-audit` for details."
                    if mcp_report.findings
                    else ""
                ),
            )
        )

    return report


def render_doctor_report(
    report: DoctorReport,
    *,
    as_json: bool = False,
    stream: TextIO | None = None,
) -> None:
    """Render a ``DoctorReport`` as JSON or an ASCII-safe Rich table."""
    target_stream = stream if stream is not None else sys.stdout
    if as_json:
        target_stream.write(json.dumps(report.to_dict(), indent=2, ensure_ascii=False) + "\n")
        return

    console = make_console(target_stream)
    border_style = {"PASS": "green", "WARN": "yellow", "FAIL": "red"}[report.verdict]
    status_style = {
        "PASS": "bold green",
        "WARN": "bold yellow",
        "FAIL": "bold red",
        "INFO": "cyan",
    }

    console.print(
        Panel(
            f"Overall: [{status_style[report.verdict]}]{report.verdict}"
            f"[/{status_style[report.verdict]}] | "
            f"Fail: {report.fail_count}, Warn: {report.warn_count}\n"
            f"Root: {report.root}",
            title="agentsync-guard doctor",
            border_style=border_style,
            box=box.ASCII,
        )
    )

    table = Table(box=box.ASCII, show_header=True, header_style="bold")
    table.add_column("Area", no_wrap=True)
    table.add_column("Status", no_wrap=True)
    table.add_column("Summary")
    table.add_column("Next Step")

    for item in report.checks:
        table.add_row(
            item.area,
            Text(item.status, style=status_style.get(item.status, "")),
            item.summary,
            item.hint,
        )
    console.print(table)
