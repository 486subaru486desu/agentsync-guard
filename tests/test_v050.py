"""Tests for v0.5.0 features: doctor, offline HTML reports, and rule templates."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from typer.testing import CliRunner

from agentsync_guard.audit import run_audit
from agentsync_guard.cli import app
from agentsync_guard.config import load_config
from agentsync_guard.doctor import run_doctor
from agentsync_guard.html_report import render_html_report
from agentsync_guard.models import AuditReport, Finding, Severity

runner = CliRunner()


def _git(cwd: Path, *args: str, email: str = "123+dev@users.noreply.github.com") -> None:
    proc = subprocess.run(
        ["git", "-c", "user.name=Test", "-c", f"user.email={email}", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert proc.returncode == 0, f"git {' '.join(args)} failed: {proc.stderr}"


def test_init_templates_and_mutual_exclusion(tmp_path: Path) -> None:
    py_dir = tmp_path / "py"
    res = runner.invoke(app, ["init", str(py_dir), "--template", "python"])
    assert res.exit_code == 0
    assert "pytest" in (py_dir / ".agents" / "rules.md").read_text(encoding="utf-8")

    ts_dir = tmp_path / "ts"
    res_ts = runner.invoke(app, ["init", str(ts_dir), "--template", "ts"])
    assert res_ts.exit_code == 0
    assert "TypeScript" in (ts_dir / ".agents" / "rules.md").read_text(encoding="utf-8")

    fs_dir = tmp_path / "fs"
    res_fs = runner.invoke(app, ["init", str(fs_dir), "--template", "fullstack"])
    assert res_fs.exit_code == 0
    assert "Full-Stack" in (fs_dir / ".agents" / "rules.md").read_text(encoding="utf-8")

    bad_tpl = runner.invoke(app, ["init", str(tmp_path / "bad"), "--template", "unknown"])
    assert bad_tpl.exit_code == 2

    existing = tmp_path / "existing.md"
    existing.write_text("# Old\n", encoding="utf-8")
    conflict = runner.invoke(
        app,
        ["init", str(tmp_path / "both"), "--from", str(existing), "--template", "python"],
    )
    assert conflict.exit_code == 2


def test_html_report_redacts_secrets_and_escapes_xss(tmp_path: Path) -> None:
    fake_tok = "ghp_" + "M" * 28
    (tmp_path / "AGENTS.md").write_text(f"TOKEN={fake_tok}\n", encoding="utf-8")
    html_file = tmp_path / "audit.html"

    res = runner.invoke(app, ["audit", str(tmp_path), "--html", str(html_file)])
    assert res.exit_code == 1
    assert html_file.is_file()
    content = html_file.read_text(encoding="utf-8")
    assert "<!DOCTYPE html>" in content
    assert "github-token" in content
    assert fake_tok not in content

    # Verify XSS escaping when a finding contains raw HTML/script tags.
    xss_report = AuditReport(
        root="<script>alert(1)</script>",
        is_git_repo=False,
        findings=[
            Finding(
                category="test",
                severity=Severity.HIGH,
                source="file",
                location="<img src=x onerror=alert(1)>",
                rule="xss-test",
                excerpt="<b>raw</b>",
                recommendation="Escape <all> HTML",
            )
        ],
    )
    rendered = render_html_report(xss_report)
    assert "<script>alert(1)</script>" not in rendered
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in rendered
    assert "&lt;img src=x onerror=alert(1)&gt;" in rendered


def test_doctor_dashboard_clean_and_warning_states(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-b", "main")
    _git(tmp_path, "config", "user.email", "123+dev@users.noreply.github.com")
    runner.invoke(app, ["init", str(tmp_path)])
    (tmp_path / ".gitignore").write_text(
        ".env\n*.key\n*.pem\ncredentials.json\ntoken.json\nauth.json\n.codex/\n",
        encoding="utf-8",
    )
    assert runner.invoke(app, ["sync", str(tmp_path)]).exit_code == 0
    assert runner.invoke(app, ["hook", "install", str(tmp_path)]).exit_code == 0
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "clean init")

    clean_res = runner.invoke(app, ["doctor", str(tmp_path), "--json"])
    assert clean_res.exit_code == 0
    payload = json.loads(clean_res.stdout)
    assert payload["verdict"] == "PASS"
    assert payload["summary"]["fail"] == 0
    assert payload["summary"]["warn"] == 0

    # Introduce drift and non-noreply email warning.
    _git(tmp_path, "config", "user.email", "personal@gmail.com")
    (tmp_path / "AGENTS.md").write_text("manual drift\n", encoding="utf-8")
    warn_report = run_doctor(tmp_path)
    assert warn_report.verdict == "WARN"
    warn_res = runner.invoke(app, ["doctor", str(tmp_path), "--strict"])
    assert warn_res.exit_code == 1

    # Also confirm audit helper works cleanly on the clean config.
    cfg = load_config(tmp_path)
    assert run_audit(tmp_path, cfg).high_count == 0
