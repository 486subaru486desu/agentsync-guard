"""Read-only remediation plan generator and safe idempotent ``.gitignore`` fixer."""

from __future__ import annotations

from pathlib import Path

from agentsync_guard.audit import _DEFAULT_GITIGNORE_CHECKS
from agentsync_guard.models import AuditReport


def _collect_missing_gitignore_patterns(
    root: Path,
    extra_patterns: list[str] | None = None,
) -> list[str]:
    gitignore_path = root / ".gitignore"
    existing_lines: list[str] = []
    if gitignore_path.is_file():
        raw_text = gitignore_path.read_text(encoding="utf-8-sig", errors="replace")
        for line in raw_text.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or stripped.startswith("!"):
                continue
            existing_lines.append(stripped.lstrip("/").lower())

    missing: list[str] = []
    for label, equivalents in _DEFAULT_GITIGNORE_CHECKS:
        if not any(eq.lower() in existing_lines for eq in equivalents):
            missing.append(label)
    for pattern in extra_patterns or []:
        cleaned = pattern.strip()
        if cleaned and cleaned.lstrip("/").lower() not in existing_lines and cleaned not in missing:
            missing.append(cleaned)
    return missing


def fix_gitignore(root: Path, extra_patterns: list[str] | None = None) -> list[str]:
    """Safely append missing sensitive file patterns to ``.gitignore`` (idempotent)."""
    missing = _collect_missing_gitignore_patterns(root, extra_patterns)
    if not missing:
        return []

    gitignore_path = root / ".gitignore"
    block_lines = ["# Added by agentsync-guard (sensitive local files)", *missing]
    block = "\n".join(block_lines) + "\n"

    if gitignore_path.is_file():
        existing = gitignore_path.read_text(encoding="utf-8-sig", errors="replace")
        separator = "" if not existing or existing.endswith("\n") else "\n"
        spacer = "\n" if existing.strip() else ""
        updated = f"{existing}{separator}{spacer}{block}"
    else:
        updated = block

    with gitignore_path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(updated)
    return missing


def build_clean_plan(
    report: AuditReport,
    *,
    noreply_email: str | None = None,
    extra_gitignore_patterns: list[str] | None = None,
) -> str:
    """Build a safe, copy-pasteable Markdown remediation plan without modifying git history."""
    lines: list[str] = [
        "# agentsync-guard Cleanup Plan",
        "",
        f"- Root: `{report.root}`",
        f"- Verdict: **{report.verdict}** "
        f"(High: {report.high_count}, Medium: {report.medium_count}, Low: {report.low_count})",
        f"- Scanned: {len(report.scanned_files)} file(s), {report.scanned_commits} commit(s)",
        "",
    ]

    if not report.findings:
        lines.extend(
            [
                "No privacy or security issues detected. Nothing to clean up.",
                "",
                "Run `agentsync-guard audit --all --strict` again before pushing publicly.",
            ]
        )
        return "\n".join(lines) + "\n"

    categories = {item.category for item in report.findings}
    step = 1

    if report.is_git_repo:
        lines.extend(
            [
                f"## {step}. Back up your repository first",
                "",
                "History rewriting is destructive. Create a mirror backup before running any "
                "`git filter-repo` command:",
                "",
                "```bash",
                "git clone --mirror . ../repo-backup.git",
                "```",
                "",
            ]
        )
        step += 1

    if "secret" in categories:
        secret_rules = sorted({item.rule for item in report.findings if item.category == "secret"})
        lines.extend(
            [
                f"## {step}. Rotate and revoke exposed credentials",
                "",
                "Deleting a secret in a new commit does **not** remove it from Git history. "
                "Rotate these credential types immediately:",
                "",
            ]
        )
        for rule in secret_rules:
            lines.append(f"- `{rule}`")
        lines.append("")
        step += 1

    root_path = Path(report.root)
    missing_patterns = _collect_missing_gitignore_patterns(root_path, extra_gitignore_patterns)
    tracked_files = sorted(
        {item.location for item in report.findings if item.category == "tracked-secret-file"}
    )
    if missing_patterns or tracked_files:
        lines.extend([f"## {step}. Patch `.gitignore` and untrack sensitive files", ""])
        if missing_patterns:
            lines.append("Run `agentsync-guard clean-plan --fix-gitignore`, or append manually:")
            lines.append("")
            lines.append("```gitignore")
            lines.extend(missing_patterns)
            lines.append("```")
            lines.append("")
        if tracked_files:
            lines.append("Stop tracking these files while keeping local copies:")
            lines.append("")
            lines.append("```bash")
            for rel_path in tracked_files:
                lines.append(f'git rm --cached "{rel_path}"')
            lines.append("```")
            lines.append("")
        step += 1

    emails = sorted({item.excerpt for item in report.findings if item.category == "git-email"})
    if emails:
        target_email = noreply_email or "<id>+<username>@users.noreply.github.com"
        lines.extend(
            [
                f"## {step}. Replace non-noreply Git commit emails",
                "",
                "Create a temporary `mailmap.txt` mapping old emails to your GitHub noreply "
                "address:",
                "",
                "```text",
            ]
        )
        for addr in emails:
            lines.append(f"{target_email} <{addr}>")
        lines.extend(
            [
                "```",
                "",
                "Then rewrite history and switch local config:",
                "",
                "```bash",
                "git filter-repo --mailmap mailmap.txt",
                f'git config user.email "{target_email}"',
                "```",
                "",
            ]
        )
        step += 1

    history_terms = any(
        item.source == "git-history" and item.category in ("secret", "custom-term", "local-path")
        for item in report.findings
    )
    if history_terms:
        lines.extend(
            [
                f"## {step}. Scrub historical strings or files",
                "",
                "Create a private `replacements.txt` (do **not** commit it) using "
                "`OLD_VALUE==>REDACTED` lines, then run:",
                "",
                "```bash",
                "git filter-repo --replace-text replacements.txt",
                "```",
                "",
                "Or remove an entire sensitive file from all commits:",
                "",
                "```bash",
                'git filter-repo --path "<sensitive-file>" --invert-paths',
                "```",
                "",
            ]
        )
        step += 1

    if any(
        item.source == "file" and item.category in ("local-path", "custom-term")
        for item in report.findings
    ):
        lines.extend(
            [
                f"## {step}. Clean current working tree files",
                "",
                "Replace machine-specific paths and private terms in these locations:",
                "",
            ]
        )
        for item in report.findings:
            if item.source == "file" and item.category in ("local-path", "custom-term"):
                lines.append(f"- `{item.location}` (`{item.rule}`: `{item.excerpt}`)")
        lines.append("")
        step += 1

    lines.extend(
        [
            f"## {step}. Re-verify before publishing",
            "",
            "```bash",
            "agentsync-guard audit --all --strict",
            "```",
            "",
            "If you rewrote history on an existing remote, coordinate before running "
            "`git push --force-with-lease`.",
        ]
    )
    return "\n".join(lines) + "\n"
