"""Tests for v0.6.0 features: presets listing, GitHub summary output, and action metadata."""

from __future__ import annotations

from pathlib import Path

import yaml
from typer.testing import CliRunner

from agentsync_guard.cli import app
from agentsync_guard.summary import render_markdown_summary

runner = CliRunner()


def test_presets_command_lists_all_presets_and_templates() -> None:
    res = runner.invoke(app, ["presets"])
    assert res.exit_code == 0
    for name in (
        "codex",
        "gemini",
        "claude",
        "cursor",
        "copilot",
        "windsurf",
        "cursor-mdc",
        "cline",
        "opencode",
        "roo",
        "aider",
    ):
        assert name in res.stdout
    for tpl in ("default", "python", "ts", "fullstack"):
        assert tpl in res.stdout


def test_audit_github_summary_appends_redacted_markdown(tmp_path: Path, monkeypatch) -> None:
    fake_tok = "ghp_" + "Q" * 28
    (tmp_path / "AGENTS.md").write_text(f"TOKEN={fake_tok}\n", encoding="utf-8")
    summary_file = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary_file))

    res = runner.invoke(app, ["audit", str(tmp_path), "--github-summary"])
    assert res.exit_code == 1
    assert summary_file.is_file()
    content = summary_file.read_text(encoding="utf-8")
    assert "### agentsync-guard audit: **FAIL**" in content
    assert "github-token" in content
    assert fake_tok not in content


def test_render_markdown_summary_clean_report(tmp_path: Path) -> None:
    from agentsync_guard.models import AuditReport

    report = AuditReport(root=str(tmp_path), is_git_repo=True, scanned_files=["a.md"])
    md = render_markdown_summary(report)
    assert "**PASS**" in md
    assert "No privacy or security issues detected." in md


def test_action_yml_marketplace_metadata_valid() -> None:
    action_path = Path(__file__).resolve().parent.parent / "action.yml"
    data = yaml.safe_load(action_path.read_text(encoding="utf-8"))
    assert data["name"] == "agentsync-guard Rule Sync & Privacy Audit"
    assert len(data["description"]) <= 125
    assert data["branding"]["icon"] == "shield"
    assert data["branding"]["color"] == "green"
    assert data["runs"]["using"] == "composite"
    assert "verdict" in data["outputs"]
