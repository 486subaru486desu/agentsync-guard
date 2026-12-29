"""Tests for privacy scanning, secret redaction, git history audit, and .gitignore checks."""

from __future__ import annotations

import subprocess
from pathlib import Path

from agentsync_guard.audit import mask_value, run_audit
from agentsync_guard.config import AuditConfig, load_config
from agentsync_guard.models import Severity


def _git(cwd: Path, *args: str, email: str = "dev@users.noreply.github.com") -> None:
    env_args = [
        "-c",
        "user.name=Test Dev",
        "-c",
        f"user.email={email}",
    ]
    proc = subprocess.run(
        ["git", *env_args, *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert proc.returncode == 0, f"git {' '.join(args)} failed: {proc.stderr}"


def test_mask_value_redacts_secrets() -> None:
    fake_key = "sk-" + "proj-" + "1234567890abcdefWXYZ"
    masked = mask_value(fake_key)
    assert fake_key not in masked
    assert masked.startswith("sk-pro")
    assert masked.endswith("WXYZ")


def test_audit_detects_secrets_paths_and_custom_terms_with_redaction(tmp_path: Path) -> None:
    fake_openai = "sk-" + "proj-" + "AbCdEfGhIjKlMnOpQrSt1234"
    fake_github = "ghp_" + "Z" * 30
    custom_term = "internal-codename-alpha"
    win_path = "C:" + "\\Users\\sampleperson\\Documents\\notes"
    mac_path = "/" + "Users/sampleperson/projects/demo"

    (tmp_path / ".gitignore").write_text(
        ".env\n*.key\n*.pem\ncredentials.json\ntoken.json\nauth.json\n.codex/\n",
        encoding="utf-8",
    )
    (tmp_path / "AGENTS.md").write_text(
        "\n".join(
            [
                "# Rules with 中文说明",
                f"OPENAI_KEY={fake_openai}",
                f"TOKEN={fake_github}",
                f"Path1: {win_path}",
                f"Path2: {mac_path}",
                f"Project: {custom_term}",
                "Placeholder: api_key = YOUR_API_KEY_HERE",
                "SafePath: C:\\Users\\<user>\\project",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    config = load_config(tmp_path, required=False)
    report = run_audit(
        tmp_path,
        config,
        scan_all=False,
        extra_sensitive_terms=[custom_term],
    )
    assert report.verdict == "FAIL"
    rules = {item.rule for item in report.findings}
    assert "openai-api-key" in rules
    assert "github-token" in rules
    assert "windows-local-path" in rules
    assert "macos-local-path" in rules
    assert "sensitive-term-1" in rules
    assert "generic-secret-assignment" not in rules

    serialized = str(report.to_dict())
    assert fake_openai not in serialized
    assert fake_github not in serialized
    assert custom_term not in serialized


def test_audit_scans_git_history_emails_and_deleted_secrets_with_chinese_names(
    tmp_path: Path,
) -> None:
    fake_deleted_token = "hf_" + "aB1cD2eF3gH4iJ5kL6mN7oP8"
    _git(tmp_path, "init", "-b", "main")
    (tmp_path / ".gitignore").write_text(
        ".env\n*.key\n*.pem\ncredentials.json\ntoken.json\nauth.json\n.codex/\n",
        encoding="utf-8",
    )
    chinese_doc = tmp_path / "说明文档.md"
    chinese_doc.write_text(f"临时密钥: {fake_deleted_token}\n", encoding="utf-8")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "添加中文文档", email="private.person@gmail.com")

    # Remove the secret in a follow-up commit; history audit must still catch it!
    chinese_doc.write_text("已经删除密钥\n", encoding="utf-8")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "清理密钥", email="12345+dev@users.noreply.github.com")

    config = load_config(tmp_path, required=False)
    report = run_audit(tmp_path, config, scan_all=True)
    assert report.is_git_repo is True
    assert report.scanned_commits == 2
    assert report.verdict == "FAIL"

    categories = {item.category for item in report.findings}
    assert "secret" in categories
    assert "git-email" in categories

    secret_findings = [item for item in report.findings if item.category == "secret"]
    assert any(
        item.source == "git-history" and "说明文档.md" in item.location
        for item in secret_findings
    )
    assert all(fake_deleted_token not in item.excerpt for item in secret_findings)

    email_findings = [item for item in report.findings if item.category == "git-email"]
    assert len(email_findings) == 1
    assert email_findings[0].excerpt == "private.person@gmail.com"


def test_audit_flags_missing_gitignore_and_tracked_env(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-b", "main")
    (tmp_path / ".env").write_text("FOO=bar\n", encoding="utf-8")
    (tmp_path / ".env.example").write_text("FOO=example\n", encoding="utf-8")
    _git(tmp_path, "add", ".env", ".env.example")
    _git(tmp_path, "commit", "-m", "init")

    config = load_config(tmp_path, required=False)
    report = run_audit(tmp_path, config, scan_all=False)
    tracked_hits = [item for item in report.findings if item.category == "tracked-secret-file"]
    assert [item.location for item in tracked_hits] == [".env"]
    assert tracked_hits[0].severity == Severity.HIGH
    assert any(item.rule == "missing-gitignore" for item in report.findings)


def test_audit_skips_custom_terms_in_own_config_file(tmp_path: Path) -> None:
    term = "legacy-handle-xyz"
    (tmp_path / "agentsync.yaml").write_text(
        f"version: 1\nsource: .agents/rules.md\naudit:\n  sensitive_terms:\n    - {term}\n",
        encoding="utf-8",
    )
    (tmp_path / ".gitignore").write_text(
        ".env\n*.key\n*.pem\ncredentials.json\ntoken.json\nauth.json\n.codex/\n",
        encoding="utf-8",
    )
    (tmp_path / ".agents").mkdir()
    (tmp_path / ".agents" / "rules.md").write_text("# Clean rules\n", encoding="utf-8")

    config = load_config(tmp_path)
    report = run_audit(tmp_path, config, scan_all=False)
    assert report.verdict == "PASS"
    assert not report.findings


def test_audit_allowed_email_and_path(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-b", "main")
    (tmp_path / ".gitignore").write_text(
        ".env\n*.key\n*.pem\ncredentials.json\ntoken.json\nauth.json\n.codex/\n",
        encoding="utf-8",
    )
    allowed_win_path = "C:" + "\\Users\\docs-bot\\workspace"
    (tmp_path / "AGENTS.md").write_text(f"Docs path: {allowed_win_path}\n", encoding="utf-8")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "init", email="team-public@corp.example")

    config = load_config(tmp_path, required=False)
    config = type(config)(
        version=config.version,
        source=config.source,
        targets=config.targets,
        audit=AuditConfig(
            allowed_emails=["team-public@corp.example"],
            allowed_paths=["docs-bot"],
        ),
    )
    report = run_audit(tmp_path, config)
    assert report.verdict == "PASS"


def test_audit_new_secret_patterns_and_inline_ignore(tmp_path: Path) -> None:
    (tmp_path / ".gitignore").write_text(
        ".env\n*.key\n*.pem\ncredentials.json\ntoken.json\nauth.json\n.codex/\n",
        encoding="utf-8",
    )
    fake_gitlab = "glpat-" + "AbCdEfGhIjKlMnOpQrSt12"
    fake_pypi = "pypi-" + "AgEIcHlwaS5vcmcCJD1234567890"
    fake_npm = "npm_" + "1234567890AbCdEfGhIjKl"
    fake_stripe = "sk_" + "live_" + "1234567890AbCdEfGhIjKl"
    fake_sendgrid = "SG." + "a" * 22 + "." + "b" * 22
    ignored_tok = "ghp_" + "X" * 28

    (tmp_path / "AGENTS.md").write_text(
        "\n".join(
            [
                f"GL={fake_gitlab}",
                f"PYPI={fake_pypi}",
                f"NPM={fake_npm}",
                f"STRIPE={fake_stripe}",
                f"SG={fake_sendgrid}",
                f"DEMO={ignored_tok}  # agentsync-guard:ignore",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    config = load_config(tmp_path, required=False)
    report = run_audit(tmp_path, config, scan_all=False)
    rules = {item.rule for item in report.findings}
    assert "gitlab-token" in rules
    assert "pypi-token" in rules
    assert "npm-token" in rules
    assert "stripe-live-key" in rules
    assert "sendgrid-api-key" in rules
    assert "github-token" not in rules
    serialized = str(report.to_dict())
    for raw in (fake_gitlab, fake_pypi, fake_npm, fake_stripe, fake_sendgrid, ignored_tok):
        assert raw not in serialized


def test_audit_max_commits_limits_history_scan(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-b", "main")
    (tmp_path / ".gitignore").write_text(
        ".env\n*.key\n*.pem\ncredentials.json\ntoken.json\nauth.json\n.codex/\n",
        encoding="utf-8",
    )
    doc = tmp_path / "notes.md"
    old_secret = "glpat-" + "OldSecretToken1234567890"
    doc.write_text(f"old={old_secret}\n", encoding="utf-8")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "c1")

    doc.write_text("clean now\n", encoding="utf-8")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "c2")

    config = load_config(tmp_path, required=False)
    limited = run_audit(tmp_path, config, scan_all=True, max_commits=1)
    assert limited.scanned_commits == 1
    assert limited.verdict == "PASS"

    full = run_audit(tmp_path, config, scan_all=True)
    assert full.scanned_commits == 2
    assert full.verdict == "FAIL"
