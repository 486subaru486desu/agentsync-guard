"""End-to-end CLI tests for ``init``, ``sync``, and ``audit``."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from agentsync_guard import __version__
from agentsync_guard.cli import app

runner = CliRunner()


def test_version_command() -> None:
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert __version__ in result.stdout


def test_init_and_sync_end_to_end(tmp_path: Path) -> None:
    init_res = runner.invoke(app, ["init", str(tmp_path)])
    assert init_res.exit_code == 0
    assert (tmp_path / "agentsync.yaml").is_file()
    assert (tmp_path / ".agents" / "rules.md").is_file()

    (tmp_path / ".gitignore").write_text(
        ".env\n*.key\n*.pem\ncredentials.json\ntoken.json\nauth.json\n.codex/\n",
        encoding="utf-8",
    )

    dry_res = runner.invoke(app, ["sync", str(tmp_path), "--dry-run"])
    assert dry_res.exit_code == 0
    assert "DRY-RUN" in dry_res.stdout
    assert not (tmp_path / "AGENTS.md").exists()

    sync_res = runner.invoke(app, ["sync", str(tmp_path)])
    assert sync_res.exit_code == 0
    assert (tmp_path / "AGENTS.md").is_file()
    assert (tmp_path / "GEMINI.md").is_file()
    assert (tmp_path / "CLAUDE.md").is_file()
    assert (tmp_path / ".cursorrules").is_file()


def test_sync_blocked_by_pre_sync_privacy_guard(tmp_path: Path) -> None:
    runner.invoke(app, ["init", str(tmp_path)])
    fake_secret = "sk-" + "ant-" + "1234567890abcdefghij1234"
    (tmp_path / ".agents" / "rules.md").write_text(
        f"# Bad rules\nkey={fake_secret}\n",
        encoding="utf-8",
    )

    blocked = runner.invoke(app, ["sync", str(tmp_path)])
    assert blocked.exit_code == 1
    assert "BLOCKED" in blocked.stdout
    assert fake_secret not in blocked.stdout
    assert not (tmp_path / "AGENTS.md").exists()


def test_audit_json_and_sensitive_file_without_config(tmp_path: Path) -> None:
    term = "secret-old-handle"
    terms_file = tmp_path / "terms.local"
    terms_file.write_text(f"# comment\n{term}\n", encoding="utf-8")
    (tmp_path / "AGENTS.md").write_text(f"Reference to {term}\n", encoding="utf-8")

    result = runner.invoke(
        app,
        ["audit", str(tmp_path), "--json", "--sensitive-file", str(terms_file)],
    )
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["verdict"] == "FAIL"
    assert payload["summary"]["high"] >= 1
    assert term not in result.stdout


def test_audit_strict_exits_nonzero_on_medium_finding(tmp_path: Path) -> None:
    sample_win_path = "C:" + "\\Users\\someone\\demo"
    (tmp_path / "AGENTS.md").write_text(f"See {sample_win_path}\n", encoding="utf-8")
    (tmp_path / ".gitignore").write_text(
        ".env\n*.key\n*.pem\ncredentials.json\ntoken.json\nauth.json\n.codex/\n",
        encoding="utf-8",
    )

    default_res = runner.invoke(app, ["audit", str(tmp_path)])
    assert default_res.exit_code == 0
    assert "WARN" in default_res.stdout

    strict_res = runner.invoke(app, ["audit", str(tmp_path), "--strict"])
    assert strict_res.exit_code == 1
