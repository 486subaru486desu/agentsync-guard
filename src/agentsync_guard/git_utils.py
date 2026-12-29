"""Safe, UTF-8-clean Git helpers for Windows, macOS, and Linux."""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

_RECORD_SEP = "\x1e"
_FIELD_SEP = "\x00"
_FMT_RECORD_SEP = "%x1e"
_FMT_FIELD_SEP = "%x00"
_HUNK_HEADER_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


@dataclass(frozen=True)
class CommitMeta:
    """Author and committer identity extracted from one commit."""

    commit: str
    short_hash: str
    author_name: str
    author_email: str
    committer_name: str
    committer_email: str


@dataclass(frozen=True)
class AddedLine:
    """One added line inside a git commit or staged diff."""

    commit: str
    short_hash: str
    file_path: str
    line: int | None
    content: str


def _run_git(root: Path, args: list[str]) -> subprocess.CompletedProcess[str] | None:
    env = os.environ.copy()
    env["GIT_OPTIONAL_LOCKS"] = "0"
    cmd = ["git", "-c", "core.quotepath=false", *args]
    try:
        return subprocess.run(
            cmd,
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            shell=False,
            check=False,
            env=env,
        )
    except FileNotFoundError:
        return None


def git_available() -> bool:
    """Return True when the ``git`` executable can be invoked."""
    try:
        proc = subprocess.run(
            ["git", "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            shell=False,
            check=False,
        )
    except FileNotFoundError:
        return False
    return proc.returncode == 0


def is_git_repo(root: Path) -> bool:
    """Return True if ``root`` sits inside a Git work tree."""
    proc = _run_git(root, ["rev-parse", "--is-inside-work-tree"])
    return proc is not None and proc.returncode == 0 and proc.stdout.strip().lower() == "true"


def has_commits(root: Path) -> bool:
    """Return True when the repository has at least one reachable commit across refs."""
    proc = _run_git(root, ["rev-list", "--all", "--count"])
    if proc is None or proc.returncode != 0:
        return False
    try:
        return int(proc.stdout.strip()) > 0
    except ValueError:
        return False


def get_repo_root(root: Path) -> Path | None:
    """Return the Git top-level directory for ``root``, if available."""
    proc = _run_git(root, ["rev-parse", "--show-toplevel"])
    if proc is None or proc.returncode != 0:
        return None
    text = proc.stdout.strip()
    return Path(text) if text else None


def get_hooks_dir(root: Path) -> Path | None:
    """Return the effective Git hooks directory (respecting ``core.hooksPath`` and worktrees)."""
    proc = _run_git(root, ["rev-parse", "--git-path", "hooks"])
    if proc is None or proc.returncode != 0:
        return None
    raw = proc.stdout.strip()
    if not raw:
        return None
    candidate = Path(raw)
    return candidate if candidate.is_absolute() else (root / candidate).resolve()


def get_git_config_value(root: Path, key: str) -> str | None:
    """Read a Git configuration value (e.g. ``user.email``) without modifying anything."""
    proc = _run_git(root, ["config", "--get", key])
    if proc is None or proc.returncode != 0:
        return None
    value = proc.stdout.strip()
    return value if value else None


def list_tracked_files(root: Path) -> list[str]:
    """Return tracked file paths relative to ``root`` using forward slashes."""
    proc = _run_git(root, ["ls-files", "-z"])
    if proc is None or proc.returncode != 0:
        return []
    return [item.replace("\\", "/") for item in proc.stdout.split("\x00") if item]


def list_staged_files(root: Path) -> list[str]:
    """Return added, copied, modified, or renamed files staged in the Git index."""
    proc = _run_git(root, ["diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z"])
    if proc is None or proc.returncode != 0:
        return []
    return [item.replace("\\", "/") for item in proc.stdout.split("\x00") if item]


def get_commit_metadata(root: Path, *, max_commits: int | None = None) -> list[CommitMeta]:
    """Read author and committer metadata for commits reachable from any ref."""
    if not has_commits(root):
        return []
    fmt = (
        f"{_FMT_RECORD_SEP}%H{_FMT_FIELD_SEP}%h{_FMT_FIELD_SEP}"
        f"%an{_FMT_FIELD_SEP}%ae{_FMT_FIELD_SEP}%cn{_FMT_FIELD_SEP}%ce"
    )
    args = ["log", "--all", f"--format={fmt}"]
    if max_commits is not None:
        args.extend(["-n", str(max_commits)])
    proc = _run_git(root, args)
    if proc is None or proc.returncode != 0:
        return []

    records: list[CommitMeta] = []
    for chunk in proc.stdout.split(_RECORD_SEP):
        cleaned = chunk.strip("\r\n")
        if not cleaned:
            continue
        parts = cleaned.split(_FIELD_SEP)
        if len(parts) != 6:
            continue
        records.append(
            CommitMeta(
                commit=parts[0],
                short_hash=parts[1],
                author_name=parts[2],
                author_email=parts[3],
                committer_name=parts[4],
                committer_email=parts[5],
            )
        )
    return records


def _clean_diff_path(raw_path: str) -> str:
    path = raw_path.strip()
    if path.startswith('"') and path.endswith('"') and len(path) >= 2:
        path = path[1:-1]
    if path.startswith("b/"):
        path = path[2:]
    return path.replace("\\", "/")


def _parse_unified_added_lines(
    diff_text: str,
    *,
    default_commit: str = "",
    default_short: str = "",
    marker_prefix: str | None = None,
) -> list[AddedLine]:
    added: list[AddedLine] = []
    current_commit = default_commit
    current_short = default_short
    current_file = ""
    next_line: int | None = None
    in_hunk = False

    for raw_line in diff_text.splitlines():
        if marker_prefix and raw_line.startswith(marker_prefix):
            parts = raw_line.split(_FIELD_SEP)
            if len(parts) == 3:
                current_commit = parts[1]
                current_short = parts[2]
            current_file = ""
            next_line = None
            in_hunk = False
            continue

        if raw_line.startswith("diff --git "):
            current_file = ""
            next_line = None
            in_hunk = False
            continue

        if raw_line.startswith("Binary files ") or raw_line == "GIT binary patch":
            in_hunk = False
            next_line = None
            continue

        if not in_hunk and raw_line.startswith("+++ "):
            target = raw_line[4:]
            current_file = "" if target == "/dev/null" else _clean_diff_path(target)
            continue

        if raw_line.startswith("@@ "):
            match = _HUNK_HEADER_RE.match(raw_line)
            if match:
                next_line = int(match.group(1))
                in_hunk = True
            else:
                in_hunk = False
                next_line = None
            continue

        if in_hunk:
            if raw_line.startswith("+") and not raw_line.startswith("+++"):
                if current_file:
                    added.append(
                        AddedLine(
                            commit=current_commit,
                            short_hash=current_short,
                            file_path=current_file,
                            line=next_line,
                            content=raw_line[1:],
                        )
                    )
                if next_line is not None:
                    next_line += 1
            elif raw_line.startswith(" "):
                if next_line is not None:
                    next_line += 1
            elif raw_line.startswith("-") or raw_line.startswith("\\ "):
                continue
            else:
                in_hunk = False
                next_line = None

    return added


def iter_added_lines(root: Path, *, max_commits: int | None = None) -> list[AddedLine]:
    """Extract added lines from commit patches across refs."""
    if not has_commits(root):
        return []

    marker = f"AGENTSYNC_COMMIT{_FMT_FIELD_SEP}%H{_FMT_FIELD_SEP}%h"
    args = [
        "log",
        "--all",
        "--no-color",
        "--no-ext-diff",
        "-p",
        "-U0",
        f"--format={marker}",
    ]
    if max_commits is not None:
        args.extend(["-n", str(max_commits)])
    proc = _run_git(root, args)
    if proc is None or proc.returncode != 0:
        return []
    return _parse_unified_added_lines(proc.stdout, marker_prefix=f"AGENTSYNC_COMMIT{_FIELD_SEP}")


def iter_staged_added_lines(root: Path) -> list[AddedLine]:
    """Extract added lines from currently staged changes in the Git index."""
    proc = _run_git(root, ["diff", "--cached", "--no-color", "--no-ext-diff", "-U0"])
    if proc is None or proc.returncode != 0:
        return []
    return _parse_unified_added_lines(proc.stdout, default_commit="staged", default_short="staged")
