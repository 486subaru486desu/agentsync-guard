"""Tests for v0.4.0 features: mcp-audit, @include, @only/@exclude, and new presets."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from agentsync_guard.cli import app
from agentsync_guard.config import (
    BUILTIN_PRESETS,
    AppConfig,
    ConfigError,
    TargetConfig,
    load_config,
)
from agentsync_guard.mcp_audit import run_mcp_audit
from agentsync_guard.rules import render_target_content, sync_rules

runner = CliRunner()


def test_new_presets_registered_and_synced(tmp_path: Path) -> None:
    for name in ("cline", "opencode", "roo", "aider"):
        assert name in BUILTIN_PRESETS
    (tmp_path / ".agents").mkdir(parents=True)
    (tmp_path / ".agents" / "rules.md").write_text("# Shared\n", encoding="utf-8")
    config = AppConfig(
        source=".agents/rules.md",
        targets=[
            TargetConfig(name=name, path=BUILTIN_PRESETS[name].path)
            for name in ("cline", "opencode", "roo", "aider")
        ],
    )
    results = sync_rules(tmp_path, config)
    assert all(item.status == "created" for item in results)
    for name in ("cline", "opencode", "roo", "aider"):
        assert (tmp_path / BUILTIN_PRESETS[name].path).is_file()


def test_conditional_blocks_and_includes(tmp_path: Path) -> None:
    snippets = tmp_path / ".agents" / "rules.d"
    snippets.mkdir(parents=True)
    (snippets / "sec.md").write_text("Never leak secrets.\n", encoding="utf-8")
    source_text = "\n".join(
        [
            "# Base",
            "<!-- @include .agents/rules.d/sec.md -->",
            "<!-- @only codex,claude -->",
            "Codex/Claude only line.",
            "<!-- @endonly -->",
            "<!-- @exclude cursor -->",
            "Hidden from cursor.",
            "<!-- @endexclude -->",
        ]
    )
    (tmp_path / ".agents" / "rules.md").write_text(source_text, encoding="utf-8")

    codex_out = render_target_content(
        tmp_path, ".agents/rules.md", source_text, TargetConfig(name="codex", path="AGENTS.md")
    )
    assert "Never leak secrets." in codex_out
    assert "Codex/Claude only line." in codex_out
    assert "Hidden from cursor." in codex_out

    cursor_out = render_target_content(
        tmp_path, ".agents/rules.md", source_text, TargetConfig(name="cursor", path=".cursorrules")
    )
    assert "Never leak secrets." in cursor_out
    assert "Codex/Claude only line." not in cursor_out
    assert "Hidden from cursor." not in cursor_out


def test_circular_include_and_traversal_rejected(tmp_path: Path) -> None:
    rules_dir = tmp_path / ".agents"
    rules_dir.mkdir(parents=True)
    (rules_dir / "a.md").write_text("<!-- @include .agents/b.md -->\n", encoding="utf-8")
    (rules_dir / "b.md").write_text("<!-- @include .agents/a.md -->\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="Circular @include"):
        render_target_content(
            tmp_path,
            ".agents/a.md",
            (rules_dir / "a.md").read_text(encoding="utf-8"),
            TargetConfig(name="codex", path="AGENTS.md"),
        )

    esc_text = "<!-- @include ../outside.md -->\n"
    with pytest.raises(ConfigError, match="escapes the project root"):
        render_target_content(
            tmp_path,
            ".agents/a.md",
            esc_text,
            TargetConfig(name="codex", path="AGENTS.md"),
        )


def test_mcp_audit_catches_invalid_json_missing_binary_and_secret(tmp_path: Path) -> None:
    fake_tok = "sk-" + "proj-" + "AbCdEfGhIjKlMnOpQrSt1234"
    local_win = "C:" + "\\Users\\sampledev\\tools\\server.py"
    good_mcp = {
        "mcpServers": {
            "python-ok": {
                "command": sys.executable,
                "args": ["-c", "print('ok')"],
                "env": {"SAFE_KEY": "${MY_SECRET}"},
            },
            "bad-server": {
                "command": "nonexistent-mcp-binary-xyz-999",
                "args": [local_win],
                "env": {"OPENAI_API_KEY": fake_tok},
            },
        }
    }
    (tmp_path / ".mcp.json").write_text(json.dumps(good_mcp), encoding="utf-8")
    (tmp_path / ".cursor").mkdir()
    (tmp_path / ".cursor" / "mcp.json").write_text('{"mcpServers": {bad json', encoding="utf-8")

    config = load_config(tmp_path, required=False)
    report = run_mcp_audit(tmp_path, config)
    assert report.verdict == "FAIL"
    rules = {item.rule for item in report.findings}
    assert "invalid-json" in rules
    assert "command-not-in-path" in rules
    assert "openai-api-key" in rules
    assert "windows-local-path" in rules
    assert fake_tok not in json.dumps(report.to_dict())

    cli_res = runner.invoke(app, ["mcp-audit", str(tmp_path), "--json"])
    assert cli_res.exit_code == 1
    assert fake_tok not in cli_res.stdout


def test_mcp_audit_empty_dir_passes(tmp_path: Path) -> None:
    res = runner.invoke(app, ["mcp-audit", str(tmp_path)])
    assert res.exit_code == 0
    assert "No MCP configuration files found" in res.stdout
