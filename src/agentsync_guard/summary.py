"""Markdown summary formatter for GitHub Actions Job Summaries and docs."""

from __future__ import annotations

from pathlib import Path

from agentsync_guard.models import AuditReport


def render_markdown_summary(report: AuditReport, *, max_rows: int = 50) -> str:
    """Render a compact, redacted Markdown summary table for ``report``."""
    lines: list[str] = [
        f"### agentsync-guard audit: **{report.verdict}**",
        "",
        f"- High: **{report.high_count}** | Medium: **{report.medium_count}** | "
        f"Low: **{report.low_count}**",
        f"- Scanned: {len(report.scanned_files)} file(s), {report.scanned_commits} commit(s)",
    ]
    if report.suppressed_count:
        lines.append(f"- Baseline suppressed: **{report.suppressed_count}**")

    if report.findings:
        lines.extend(
            [
                "",
                "| Severity | Category | Rule | Location | Match (redacted) |",
                "| :--- | :--- | :--- | :--- | :--- |",
            ]
        )
        for item in report.findings[:max_rows]:
            lines.append(
                f"| {item.severity.value.upper()} | {item.category} | `{item.rule}` | "
                f"`{item.location}` | `{item.excerpt}` |"
            )
        remaining = len(report.findings) - max_rows
        if remaining > 0:
            lines.append(f"\n_...and {remaining} more finding(s)._")
    else:
        lines.extend(["", "No privacy or security issues detected."])

    return "\n".join(lines) + "\n"


def append_markdown_summary(report: AuditReport, path: Path) -> None:
    """Append the rendered Markdown summary to ``path`` (e.g. ``GITHUB_STEP_SUMMARY``)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(render_markdown_summary(report))
