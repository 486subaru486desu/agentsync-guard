"""Safe Git ``pre-commit`` hook installation, removal, and status checks."""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from pathlib import Path

from agentsync_guard.git_utils import get_hooks_dir, git_available, is_git_repo

HOOK_MARKER = "# agentsync-guard:managed-hook"


class HookError(RuntimeError):
    """Raised when hook operations cannot proceed safely."""


@dataclass(frozen=True)
class HookResult:
    """Outcome of a hook install, uninstall, or status query."""

    status: str  # installed, updated, removed, absent, managed, unmanaged, refused
    hook_path: str
    message: str


def _build_hook_script(
    *,
    staged: bool = False,
    scan_all: bool = False,
    strict: bool = False,
    no_history: bool = True,
) -> str:
    flags: list[str] = []
    if staged:
        flags.append("--staged")
    else:
        if scan_all:
            flags.append("--all")
        if no_history:
            flags.append("--no-history")
    if strict:
        flags.append("--strict")
    flag_str = (" " + " ".join(flags)) if flags else ""

    return f"""#!/bin/sh
{HOOK_MARKER}
# Installed by `agentsync-guard hook install`.
# Remove with `agentsync-guard hook uninstall`.

set -e

if command -v agentsync-guard >/dev/null 2>&1; then
  agentsync-guard audit{flag_str}
elif [ -x ".venv/Scripts/agentsync-guard.exe" ]; then
  ".venv/Scripts/agentsync-guard.exe" audit{flag_str}
elif [ -x ".venv/bin/agentsync-guard" ]; then
  ".venv/bin/agentsync-guard" audit{flag_str}
elif command -v python3 >/dev/null 2>&1 && python3 -c "import agentsync_guard" >/dev/null 2>&1; then
  python3 -m agentsync_guard audit{flag_str}
elif command -v python >/dev/null 2>&1 && python -c "import agentsync_guard" >/dev/null 2>&1; then
  python -m agentsync_guard audit{flag_str}
else
  echo "[agentsync-guard] CLI not found in current environment. Skipping pre-commit audit." >&2
  exit 0
fi
"""


def _resolve_pre_commit_path(root: Path) -> Path:
    if not git_available():
        raise HookError("Git executable not found in PATH.")
    if not is_git_repo(root):
        raise HookError(f"Not a Git repository: {root}")
    hooks_dir = get_hooks_dir(root)
    if hooks_dir is None:
        raise HookError(f"Could not locate Git hooks directory for: {root}")
    return hooks_dir / "pre-commit"


def _is_managed_hook(hook_path: Path) -> bool:
    try:
        content = hook_path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return False
    return HOOK_MARKER in content


def _make_executable(path: Path) -> None:
    try:
        current = os.stat(path).st_mode
        os.chmod(path, current | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    except OSError:
        # Windows filesystems may ignore POSIX execute bits; Git Bash checks shebang.
        pass


def install_hook(
    root: Path,
    *,
    force: bool = False,
    staged: bool = False,
    scan_all: bool = False,
    strict: bool = False,
    no_history: bool = True,
) -> HookResult:
    """Install a managed ``pre-commit`` hook running ``agentsync-guard audit``."""
    hook_path = _resolve_pre_commit_path(root.resolve())
    existed = hook_path.exists()
    managed = existed and _is_managed_hook(hook_path)

    if existed and not managed and not force:
        return HookResult(
            status="refused",
            hook_path=str(hook_path),
            message=(
                "An existing custom pre-commit hook was found. "
                "Review it and pass --force to replace it."
            ),
        )

    hook_path.parent.mkdir(parents=True, exist_ok=True)
    script = _build_hook_script(
        staged=staged,
        scan_all=scan_all,
        strict=strict,
        no_history=no_history,
    )
    with hook_path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(script)
    _make_executable(hook_path)

    if existed:
        return HookResult(
            status="updated",
            hook_path=str(hook_path),
            message="Updated managed pre-commit hook.",
        )
    return HookResult(
        status="installed",
        hook_path=str(hook_path),
        message="Installed agentsync-guard pre-commit hook.",
    )


def uninstall_hook(root: Path, *, force: bool = False) -> HookResult:
    """Remove the managed ``pre-commit`` hook without deleting custom hooks."""
    hook_path = _resolve_pre_commit_path(root.resolve())
    if not hook_path.exists():
        return HookResult(
            status="absent",
            hook_path=str(hook_path),
            message="No pre-commit hook is installed.",
        )
    if not _is_managed_hook(hook_path) and not force:
        return HookResult(
            status="refused",
            hook_path=str(hook_path),
            message=(
                "Existing pre-commit hook is not managed by agentsync-guard. "
                "Leaving it untouched (pass --force to remove anyway)."
            ),
        )
    hook_path.unlink()
    return HookResult(
        status="removed",
        hook_path=str(hook_path),
        message="Removed pre-commit hook.",
    )


def hook_status(root: Path) -> HookResult:
    """Report whether a managed ``pre-commit`` hook is currently installed."""
    hook_path = _resolve_pre_commit_path(root.resolve())
    if not hook_path.exists():
        return HookResult(
            status="absent",
            hook_path=str(hook_path),
            message="Not installed.",
        )
    if _is_managed_hook(hook_path):
        return HookResult(
            status="managed",
            hook_path=str(hook_path),
            message="Managed agentsync-guard pre-commit hook is installed.",
        )
    return HookResult(
        status="unmanaged",
        hook_path=str(hook_path),
        message="A custom (unmanaged) pre-commit hook is present.",
    )
