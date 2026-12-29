"""Safe working-tree sanitizer for local home paths and custom sensitive terms."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from agentsync_guard.audit import (
    _LINUX_HOME_PATH_RE,
    _MACOS_USER_PATH_RE,
    _WINDOWS_USER_PATH_RE,
    _collect_files_to_scan,
    _has_inline_ignore,
    _is_safe_path,
)
from agentsync_guard.config import AppConfig
from agentsync_guard.rules import make_unified_diff, normalize_newlines


@dataclass(frozen=True)
class SanitizeFileResult:
    """Change summary for one file inspected by ``sanitize_workspace``."""

    path: str
    replacements: int
    diff: str
    applied: bool


def _replace_local_paths_in_line(
    line_text: str,
    *,
    allowed_paths: list[str],
    user_placeholder: str,
) -> tuple[str, int]:
    count = 0
    updated = line_text

    def _win_sub(match: re.Match[str]) -> str:
        nonlocal count
        full = match.group(0)
        username = match.group(1)
        if _is_safe_path(full, username, allowed_paths):
            return full
        count += 1
        start, end = match.span(1)
        rel_start = start - match.start(0)
        rel_end = end - match.start(0)
        return f"{full[:rel_start]}{user_placeholder}{full[rel_end:]}"

    def _posix_sub(match: re.Match[str]) -> str:
        nonlocal count
        full = match.group(0)
        username = match.group(1)
        if _is_safe_path(full, username, allowed_paths):
            return full
        count += 1
        start, end = match.span(1)
        rel_start = start - match.start(0)
        rel_end = end - match.start(0)
        return f"{full[:rel_start]}{user_placeholder}{full[rel_end:]}"

    updated = _WINDOWS_USER_PATH_RE.sub(_win_sub, updated)
    updated = _MACOS_USER_PATH_RE.sub(_posix_sub, updated)
    updated = _LINUX_HOME_PATH_RE.sub(_posix_sub, updated)
    return updated, count


def _replace_custom_terms_in_line(
    line_text: str,
    *,
    terms: list[str],
    replacement: str,
) -> tuple[str, int]:
    count = 0
    updated = line_text
    for term in terms:
        if not term:
            continue
        pattern = re.compile(re.escape(term), re.IGNORECASE)

        def _term_sub(match: re.Match[str]) -> str:
            nonlocal count
            count += 1
            return replacement

        updated = pattern.sub(_term_sub, updated)
    return updated, count


def sanitize_workspace(
    root: Path,
    config: AppConfig,
    *,
    scan_all: bool = False,
    apply: bool = False,
    extra_sensitive_terms: list[str] | None = None,
    user_placeholder: str = "<user>",
    term_replacement: str = "[REDACTED]",
    sanitize_paths: bool = True,
) -> list[SanitizeFileResult]:
    """Replace local home usernames and custom sensitive terms in working-tree text files.

    Defaults to dry-run (``apply=False``). Never rewrites Git history.
    """
    root_resolved = root.resolve()
    config_rel: str | None = None
    if config.config_path is not None and config.config_path.is_file():
        try:
            config_rel = config.config_path.resolve().relative_to(root_resolved).as_posix()
        except ValueError:
            config_rel = None

    terms = list(dict.fromkeys([*config.audit.sensitive_terms, *(extra_sensitive_terms or [])]))
    files = _collect_files_to_scan(root_resolved, config, scan_all=scan_all)
    results: list[SanitizeFileResult] = []

    for rel_path in files:
        full_path = root_resolved / rel_path
        try:
            original_raw = full_path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError):
            continue

        original = normalize_newlines(original_raw)
        skip_terms = config_rel is not None and rel_path == config_rel
        new_lines: list[str] = []
        file_replacements = 0

        for line in original.splitlines(keepends=True):
            if _has_inline_ignore(line):
                new_lines.append(line)
                continue
            updated_line = line
            if sanitize_paths:
                updated_line, n_paths = _replace_local_paths_in_line(
                    updated_line,
                    allowed_paths=config.audit.allowed_paths,
                    user_placeholder=user_placeholder,
                )
                file_replacements += n_paths
            if not skip_terms and terms:
                updated_line, n_terms = _replace_custom_terms_in_line(
                    updated_line,
                    terms=terms,
                    replacement=term_replacement,
                )
                file_replacements += n_terms
            new_lines.append(updated_line)

        if file_replacements == 0:
            continue

        updated_text = "".join(new_lines)
        diff = make_unified_diff(original, updated_text, rel_path)
        if apply:
            with full_path.open("w", encoding="utf-8", newline="\n") as fh:
                fh.write(updated_text)
        results.append(
            SanitizeFileResult(
                path=rel_path,
                replacements=file_replacements,
                diff=diff,
                applied=apply,
            )
        )
    return results
