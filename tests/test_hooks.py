"""Tests for Git pre-commit hook installation, status, and safe removal."""

from __future__ import annotations

import subprocess
from pathlib import Path

from agentsync_guard.hooks import (
    HOOK_MARKER,
    HookError,
    hook_status,
    install_hook,
    uninstall_hook,
)


def _git(cwd: Path, *args: str) -> None:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert proc.returncode == 0, f"git {' '.join(args)} failed: {proc.stderr}"


def test_hook_lifecycle_install_status_uninstall(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-b", "main")

    assert hook_status(tmp_path).status == "absent"

    installed = install_hook(tmp_path, scan_all=True, strict=True)
    assert installed.status == "installed"
    hook_file = Path(installed.hook_path)
    content = hook_file.read_text(encoding="utf-8")
    assert HOOK_MARKER in content
    assert "--all" in content
    assert "--strict" in content
    assert "--no-history" in content

    assert hook_status(tmp_path).status == "managed"

    updated = install_hook(tmp_path, scan_all=False, no_history=False)
    assert updated.status == "updated"
    assert "--all" not in hook_file.read_text(encoding="utf-8")

    removed = uninstall_hook(tmp_path)
    assert removed.status == "removed"
    assert not hook_file.exists()
    assert uninstall_hook(tmp_path).status == "absent"


def test_hook_refuses_to_overwrite_or_delete_custom_hook(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-b", "main")
    custom_hook = tmp_path / ".git" / "hooks" / "pre-commit"
    custom_hook.parent.mkdir(parents=True, exist_ok=True)
    custom_hook.write_text("#!/bin/sh\necho custom\n", encoding="utf-8")

    assert hook_status(tmp_path).status == "unmanaged"
    assert install_hook(tmp_path).status == "refused"
    assert "echo custom" in custom_hook.read_text(encoding="utf-8")
    assert uninstall_hook(tmp_path).status == "refused"
    assert custom_hook.exists()

    forced = install_hook(tmp_path, force=True)
    assert forced.status == "updated"
    assert HOOK_MARKER in custom_hook.read_text(encoding="utf-8")


def test_hook_respects_custom_hooks_path(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-b", "main")
    custom_dir = tmp_path / ".githooks"
    custom_dir.mkdir()
    _git(tmp_path, "config", "core.hooksPath", ".githooks")

    res = install_hook(tmp_path)
    assert res.status == "installed"
    assert Path(res.hook_path).resolve() == (custom_dir / "pre-commit").resolve()


def test_hook_errors_outside_git_repo(tmp_path: Path) -> None:
    try:
        install_hook(tmp_path)
    except HookError as exc:
        assert "Not a Git repository" in str(exc)
    else:
        raise AssertionError("Expected HookError outside a Git repository")
