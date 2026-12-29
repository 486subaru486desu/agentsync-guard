"""Tests for v0.7.0 features: watch, sanitize, SVG badge, JWT/DB rules, and guardignore."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

from typer.testing import CliRunner

from agentsync_guard.audit import run_audit
from agentsync_guard.badge import render_badge_svg
from agentsync_guard.cli import app
from agentsync_guard.config import load_config
from agentsync_guard.models import AuditReport
from agentsync_guard.sanitize import sanitize_workspace
from agentsync_guard.watcher import watch_loop

runner = CliRunner()


def test_db_connection_string_jwt_and_guardignore(tmp_path: Path) -> None:
    (tmp_path / ".gitignore").write_text(
        ".env\n*.key\n*.pem\ncredentials.json\ntoken.json\nauth.json\n.codex/\n",
        encoding="utf-8",
    )
    fake_db_pass = "SuperStr0ngDBPass99"
    fake_jwt = (
        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
        + "eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6IkRlbW8ifQ."
        + "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"
    )
    (tmp_path / "AGENTS.md").write_text(
        "\n".join(
            [
                f"DATABASE_URL=postgresql://admin:{fake_db_pass}@db.internal:5432/prod",
                "EXAMPLE_URL=postgres://user:password@localhost:5432/dev",
                f"JWT={fake_jwt}",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    # Ignored fixture file must be skipped by .agentsync-guardignore.
    (tmp_path / ".agentsync-guardignore").write_text("ignored_dir/*\n", encoding="utf-8")
    ign = tmp_path / "ignored_dir"
    ign.mkdir()
    (ign / "sample.md").write_text(f"JWT={fake_jwt}\n", encoding="utf-8")

    config = load_config(tmp_path, required=False)
    report = run_audit(tmp_path, config, scan_all=True)
    rules = {item.rule for item in report.findings}
    assert "db-connection-string" in rules
    assert "jwt-token" in rules
    assert all("ignored_dir" not in item.location for item in report.findings)
    serialized = json.dumps(report.to_dict())
    assert fake_db_pass not in serialized
    assert fake_jwt not in serialized
    # Ensure placeholder 'password' did not trigger a false positive.
    db_hits = [item for item in report.findings if item.rule == "db-connection-string"]
    assert len(db_hits) == 1


def test_sanitize_dry_run_and_apply_respects_inline_ignore(tmp_path: Path) -> None:
    win_path = "C:" + "\\Users\\realperson\\notes"
    mac_path = "/" + "Users/realperson/code"
    term = "legacy-alias-99"
    doc = tmp_path / "AGENTS.md"
    doc.write_text(
        "\n".join(
            [
                f"Win: {win_path}",
                f"Mac: {mac_path}",
                f"Handle: {term}",
                f"Keep: {win_path}  # agentsync-guard:ignore",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    config = load_config(tmp_path, required=False)

    dry = sanitize_workspace(tmp_path, config, apply=False, extra_sensitive_terms=[term])
    assert len(dry) == 1
    assert dry[0].replacements == 3
    assert "realperson" in doc.read_text(encoding="utf-8")

    applied = sanitize_workspace(tmp_path, config, apply=True, extra_sensitive_terms=[term])
    assert len(applied) == 1
    updated = doc.read_text(encoding="utf-8")
    assert "Win: C:\\Users\\<user>\\notes" in updated
    assert "Mac: /Users/<user>/code" in updated
    assert "Handle: [REDACTED]" in updated
    assert "Keep: C:\\Users\\realperson\\notes  # agentsync-guard:ignore" in updated


def test_badge_svg_valid_and_cli_export(tmp_path: Path) -> None:
    clean = AuditReport(root=str(tmp_path), is_git_repo=True)
    svg = render_badge_svg(clean)
    ET.fromstring(svg)
    assert "#3fb950" in svg
    assert "PASS" in svg

    badge_path = tmp_path / "assets" / "privacy.svg"
    res = runner.invoke(app, ["audit", str(tmp_path), "--badge", str(badge_path)])
    assert res.exit_code == 0
    assert badge_path.is_file()
    ET.fromstring(badge_path.read_text(encoding="utf-8"))


def test_watch_loop_triggers_callback_on_source_change(tmp_path: Path) -> None:
    runner.invoke(app, ["init", str(tmp_path)])
    events: list[list[str]] = []

    def _load():
        return load_config(tmp_path)

    def _on_change(_cfg, changed: list[str]) -> None:
        events.append(changed)

    # First verify no trigger when unchanged.
    assert watch_loop(tmp_path, _load, _on_change, interval=0.01, max_cycles=1) == 0
    assert events == []

    # Trigger when source changes mid-watch via a wrapped loader.
    src = tmp_path / ".agents" / "rules.md"
    step = {"n": 0}

    def _mutating_load():
        step["n"] += 1
        if step["n"] == 2:
            src.write_text("# Changed during watch\n", encoding="utf-8")
        return load_config(tmp_path)

    count = watch_loop(tmp_path, _mutating_load, _on_change, interval=0.01, max_cycles=1)
    assert count == 1
    assert ".agents/rules.md" in events[0]
