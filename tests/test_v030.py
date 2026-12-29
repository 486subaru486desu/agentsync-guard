"""Tests for v0.3.0 features: pull, staged audit, baseline, SARIF, and clean-plan."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from typer.testing import CliRunner

from agentsync_guard.audit import run_audit, run_staged_audit
from agentsync_guard.baseline import load_baseline, write_baseline
from agentsync_guard.clean_plan import build_clean_plan, fix_gitignore
from agentsync_guard.cli import app
from agentsync_guard.config import load_config
from agentsync_guard.hooks import install_hook
from agentsync_guard.sarif import report_to_sarif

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


def test_pull_bidirectional_sync_and_privacy_gate(tmp_path: Path) -> None:
    runner.invoke(app, ["init", str(tmp_path)])
    (tmp_path / ".gitignore").write_text(
        ".env\n*.key\n*.pem\ncredentials.json\ntoken.json\nauth.json\n.codex/\n",
        encoding="utf-8",
    )
    assert runner.invoke(app, ["sync", str(tmp_path)]).exit_code == 0

    # Edit AGENTS.md directly and dry-run pull back.
    agents = tmp_path / "AGENTS.md"
    agents.write_text(
        agents.read_text(encoding="utf-8") + "\n- Added from Codex session\n",
        encoding="utf-8",
    )
    dry = runner.invoke(app, ["pull", "codex", str(tmp_path), "--dry-run"])
    assert dry.exit_code == 0
    assert "DRY-RUN" in dry.stdout
    assert "Added from Codex session" not in (tmp_path / ".agents" / "rules.md").read_text(
        encoding="utf-8"
    )

    # Real pull updates .agents/rules.md without managed header comments.
    pulled = runner.invoke(app, ["pull", "codex", str(tmp_path)])
    assert pulled.exit_code == 0
    assert "PULLED" in pulled.stdout
    src_text = (tmp_path / ".agents" / "rules.md").read_text(encoding="utf-8")
    assert "Added from Codex session" in src_text
    assert "agentsync-guard:managed" not in src_text

    # Re-sync propagates to GEMINI.md and CLAUDE.md.
    assert runner.invoke(app, ["sync", str(tmp_path), "--force"]).exit_code == 0
    assert "Added from Codex session" in (tmp_path / "GEMINI.md").read_text(encoding="utf-8")

    # Pre-pull privacy gate blocks secrets.
    fake_tok = "glpat-" + "AbCdEfGhIjKlMnOpQrSt12"
    agents.write_text(
        agents.read_text(encoding="utf-8") + f"\nTOKEN={fake_tok}\n",
        encoding="utf-8",
    )
    blocked = runner.invoke(app, ["pull", "codex", str(tmp_path)])
    assert blocked.exit_code == 1
    assert "BLOCKED" in blocked.stdout
    assert fake_tok not in blocked.stdout


def test_staged_audit_and_default_staged_hook(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-b", "main")
    (tmp_path / ".gitignore").write_text(
        ".env\n*.key\n*.pem\ncredentials.json\ntoken.json\nauth.json\n.codex/\n",
        encoding="utf-8",
    )
    (tmp_path / "README.md").write_text("# Clean\n", encoding="utf-8")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "initial")

    # Unstaged secret is ignored by --staged, staged secret and .env are caught!
    fake_tok = "npm_" + "1234567890AbCdEfGhIjKl"
    (tmp_path / "unstaged.txt").write_text(f"tok={fake_tok}\n", encoding="utf-8")
    config = load_config(tmp_path, required=False)
    clean_report = run_staged_audit(tmp_path, config)
    assert clean_report.verdict == "PASS"

    (tmp_path / "app.py").write_text(f"TOKEN = '{fake_tok}'\n", encoding="utf-8")
    (tmp_path / ".env").write_text("SECRET=1\n", encoding="utf-8")
    _git(tmp_path, "add", "-f", "app.py", ".env")

    staged_res = runner.invoke(app, ["audit", str(tmp_path), "--staged"])
    assert staged_res.exit_code == 1
    assert "npm-token" in staged_res.stdout
    assert "staged-sensitive-filename" in staged_res.stdout
    assert fake_tok not in staged_res.stdout

    # Hook install defaults to --staged.
    installed = install_hook(tmp_path, staged=True)
    assert "--staged" in Path(installed.hook_path).read_text(encoding="utf-8")


def test_baseline_write_and_suppression(tmp_path: Path) -> None:
    (tmp_path / ".gitignore").write_text(
        ".env\n*.key\n*.pem\ncredentials.json\ntoken.json\nauth.json\n.codex/\n",
        encoding="utf-8",
    )
    old_path = "C:" + "\\Users\\oldperson\\docs"
    (tmp_path / "AGENTS.md").write_text(f"Old: {old_path}\n", encoding="utf-8")

    config = load_config(tmp_path, required=False)
    report1 = run_audit(tmp_path, config)
    assert report1.medium_count == 1

    baseline_file = tmp_path / ".agentsync-baseline.json"
    count = write_baseline(report1, baseline_file)
    assert count == 1
    fps = load_baseline(baseline_file)

    # Shift line number; fingerprint stays stable and suppresses the known item.
    (tmp_path / "AGENTS.md").write_text(f"\n\nOld: {old_path}\n", encoding="utf-8")
    report2 = run_audit(tmp_path, config, baseline_fingerprints=fps)
    assert report2.verdict == "PASS"
    assert report2.suppressed_count == 1

    # Adding a brand-new secret still fails CI even with the baseline active!
    new_tok = "pypi-" + "AgEIcHlwaS5vcmcCJD1234567890"
    (tmp_path / "AGENTS.md").write_text(
        f"\n\nOld: {old_path}\nTOKEN={new_tok}\n",
        encoding="utf-8",
    )
    res = runner.invoke(
        app,
        ["audit", str(tmp_path), "--baseline", str(baseline_file), "--strict"],
    )
    assert res.exit_code == 1
    assert "pypi-token" in res.stdout
    assert "Suppressed (baseline): 1" in res.stdout
    assert new_tok not in res.stdout


def test_sarif_output_structure_and_redaction(tmp_path: Path) -> None:
    fake_tok = "sk_" + "live_" + "1234567890AbCdEfGhIjKl"
    (tmp_path / "AGENTS.md").write_text(f"KEY={fake_tok}\n", encoding="utf-8")
    config = load_config(tmp_path, required=False)
    report = run_audit(tmp_path, config)
    sarif = report_to_sarif(report)
    assert sarif["version"] == "2.1.0"
    assert sarif["runs"][0]["tool"]["driver"]["name"] == "agentsync-guard"
    assert len(sarif["runs"][0]["results"]) >= 1
    assert fake_tok not in json.dumps(sarif)

    cli_res = runner.invoke(app, ["audit", str(tmp_path), "--sarif"])
    assert cli_res.exit_code == 1
    parsed = json.loads(cli_res.stdout)
    assert parsed["version"] == "2.1.0"
    assert fake_tok not in cli_res.stdout


def test_clean_plan_and_idempotent_fix_gitignore(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-b", "main")
    (tmp_path / ".env").write_text("A=1\n", encoding="utf-8")
    _git(tmp_path, "add", ".env")
    _git(tmp_path, "commit", "-m", "init", email="private@gmail.com")

    config = load_config(tmp_path, required=False)
    report = run_audit(tmp_path, config, scan_all=True)
    plan = build_clean_plan(
        report,
        noreply_email="999+user@users.noreply.github.com",
    )
    assert "git clone --mirror" in plan
    assert 'git rm --cached ".env"' in plan
    assert "999+user@users.noreply.github.com <private@gmail.com>" in plan
    assert "git filter-repo --mailmap mailmap.txt" in plan

    added_first = fix_gitignore(tmp_path)
    assert ".env" in added_first
    assert "*.key" in added_first
    added_second = fix_gitignore(tmp_path)
    assert added_second == []
