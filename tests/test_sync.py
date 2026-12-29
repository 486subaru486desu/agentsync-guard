"""Tests for rule rendering, diffing, UTF-8/CRLF handling, and conflict detection."""

from __future__ import annotations

from pathlib import Path

import pytest

from agentsync_guard.config import (
    CURSOR_MDC_FRONTMATTER,
    AppConfig,
    ConfigError,
    TargetConfig,
    load_config,
)
from agentsync_guard.rules import inspect_status, strip_managed_and_frontmatter, sync_rules
from agentsync_guard.templates import DEFAULT_CONFIG_YAML


def _setup_project(tmp_path: Path, rules_text: str = "# Rules\n\nFollow 中文规范。\n") -> AppConfig:
    (tmp_path / "agentsync.yaml").write_text(DEFAULT_CONFIG_YAML, encoding="utf-8")
    source = tmp_path / ".agents" / "rules.md"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(rules_text, encoding="utf-8")
    return load_config(tmp_path)


def test_sync_creates_all_targets_and_is_idempotent(tmp_path: Path) -> None:
    config = _setup_project(tmp_path)

    first = sync_rules(tmp_path, config)
    assert [item.status for item in first] == ["created", "created", "created", "created"]
    for rel in ("AGENTS.md", "GEMINI.md", "CLAUDE.md", ".cursorrules"):
        content = (tmp_path / rel).read_text(encoding="utf-8")
        assert "agentsync-guard:managed" in content
        assert "Follow 中文规范。" in content

    second = sync_rules(tmp_path, config)
    assert [item.status for item in second] == ["unchanged", "unchanged", "unchanged", "unchanged"]


def test_sync_dry_run_does_not_write_files(tmp_path: Path) -> None:
    config = _setup_project(tmp_path)

    results = sync_rules(tmp_path, config, dry_run=True)
    assert all(item.status == "dry-run" for item in results)
    assert all("+Follow 中文规范。" in item.diff for item in results)
    assert not (tmp_path / "AGENTS.md").exists()


def test_sync_detects_unmanaged_and_manual_edit_conflicts(tmp_path: Path) -> None:
    config = _setup_project(tmp_path)
    (tmp_path / "AGENTS.md").write_text("# Hand-written rules\n", encoding="utf-8")

    first = sync_rules(tmp_path, config)
    statuses = {item.name: item.status for item in first}
    assert statuses["codex"] == "conflict"
    assert statuses["gemini"] == "created"
    assert (tmp_path / "AGENTS.md").read_text(encoding="utf-8") == "# Hand-written rules\n"

    # Manually edit a managed file to trigger drift conflict.
    gemini = tmp_path / "GEMINI.md"
    gemini.write_text(
        gemini.read_text(encoding="utf-8") + "\n- Manual tweak\n",
        encoding="utf-8",
    )
    second = sync_rules(tmp_path, config)
    statuses2 = {item.name: item.status for item in second}
    assert statuses2["codex"] == "conflict"
    assert statuses2["gemini"] == "conflict"

    # Force overwrites both cleanly.
    forced = sync_rules(tmp_path, config, force=True)
    statuses3 = {item.name: item.status for item in forced}
    assert statuses3["codex"] == "updated"
    assert statuses3["gemini"] == "updated"
    assert "Manual tweak" not in gemini.read_text(encoding="utf-8")


def test_sync_handles_crlf_without_false_conflict(tmp_path: Path) -> None:
    config = _setup_project(tmp_path)
    sync_rules(tmp_path, config)

    # Simulate Windows CRLF checkout on an unchanged managed file.
    agents = tmp_path / "AGENTS.md"
    crlf_bytes = agents.read_text(encoding="utf-8").replace("\n", "\r\n").encode("utf-8")
    agents.write_bytes(crlf_bytes)

    # Update source rules; AGENTS.md should update cleanly, not report a conflict.
    (tmp_path / ".agents" / "rules.md").write_text("# Updated\n\n新规则内容。\n", encoding="utf-8")
    results = sync_rules(tmp_path, config)
    statuses = {item.name: item.status for item in results}
    assert statuses["codex"] == "updated"
    assert "新规则内容。" in agents.read_text(encoding="utf-8")


def test_sync_supports_extra_file_and_nested_target(tmp_path: Path) -> None:
    (tmp_path / ".agents").mkdir(parents=True)
    (tmp_path / ".agents" / "rules.md").write_text("# Base\n", encoding="utf-8")
    (tmp_path / ".agents" / "codex-extra.md").write_text("# Codex Extra\n", encoding="utf-8")

    config = AppConfig(
        source=".agents/rules.md",
        targets=[
            TargetConfig(
                name="codex",
                path="AGENTS.md",
                extra_file=".agents/codex-extra.md",
            ),
            TargetConfig(
                name="copilot",
                path=".github/copilot-instructions.md",
                header="> Copilot instructions",
            ),
        ],
    )
    results = sync_rules(tmp_path, config)
    assert [item.status for item in results] == ["created", "created"]
    assert "Codex Extra" in (tmp_path / "AGENTS.md").read_text(encoding="utf-8")
    assert "> Copilot instructions" in (
        tmp_path / ".github" / "copilot-instructions.md"
    ).read_text(encoding="utf-8")


def test_sync_rejects_path_traversal(tmp_path: Path) -> None:
    (tmp_path / ".agents").mkdir(parents=True)
    (tmp_path / ".agents" / "rules.md").write_text("# Base\n", encoding="utf-8")
    config = AppConfig(
        source=".agents/rules.md",
        targets=[TargetConfig(name="evil", path="../outside.md")],
    )
    with pytest.raises(ConfigError, match="escapes the project root"):
        sync_rules(tmp_path, config)


def test_cursor_mdc_frontmatter_preserved_and_drift_checked(tmp_path: Path) -> None:
    (tmp_path / ".agents").mkdir(parents=True)
    (tmp_path / ".agents" / "rules.md").write_text("# Shared Rules\n", encoding="utf-8")
    config = AppConfig(
        source=".agents/rules.md",
        targets=[
            TargetConfig(
                name="cursor-mdc",
                path=".cursor/rules/agentsync.mdc",
                frontmatter=CURSOR_MDC_FRONTMATTER,
            ),
            TargetConfig(name="windsurf", path=".windsurfrules"),
        ],
    )
    sync_rules(tmp_path, config)
    mdc = tmp_path / ".cursor" / "rules" / "agentsync.mdc"
    text = mdc.read_text(encoding="utf-8")
    assert text.startswith("---\ndescription:")
    assert "alwaysApply: true" in text
    assert "<!-- agentsync-guard:managed" in text

    statuses = {item.name: item.status for item in inspect_status(tmp_path, config)}
    assert statuses == {"cursor-mdc": "in-sync", "windsurf": "in-sync"}

    # Update source -> outdated
    (tmp_path / ".agents" / "rules.md").write_text("# Shared Rules v2\n", encoding="utf-8")
    # Manually alter windsurf -> modified
    (tmp_path / ".windsurfrules").write_text(
        (tmp_path / ".windsurfrules").read_text(encoding="utf-8") + "\n- manual\n",
        encoding="utf-8",
    )
    statuses_after = {item.name: item.status for item in inspect_status(tmp_path, config)}
    assert statuses_after == {"cursor-mdc": "outdated", "windsurf": "modified"}

    # Importing back strips frontmatter and managed marker cleanly.
    imported = strip_managed_and_frontmatter(text)
    assert imported == "# Shared Rules\n"
