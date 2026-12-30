"""Regression tests for multi-target preflight, includes and bidirectional sync."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from agentsync_guard.audit import run_audit
from agentsync_guard.cli import app
from agentsync_guard.config import ConfigError, load_config
from agentsync_guard.rules import sync_rules
from agentsync_guard.watcher import watch_loop

runner = CliRunner()


@pytest.fixture
def project(tmp_path: Path) -> Path:
    assert runner.invoke(app, ["init", str(tmp_path)]).exit_code == 0
    (tmp_path / ".agents/rules.md").write_text("Shared\n", encoding="utf-8")
    return tmp_path


def test_abort_on_conflict_holds_back_other_targets(project: Path) -> None:
    manual = project / "CLAUDE.md"
    manual.write_text("Manual\n", encoding="utf-8")
    sync = ["sync", str(project), "--abort-on-conflict"]
    for options in ([], ["--dry-run"]):
        result = runner.invoke(app, [*sync, *options])
        assert result.exit_code == 1
        assert "CONFLICT" in result.stdout and "SKIPPED" in result.stdout
        assert not (project / "AGENTS.md").exists()
        assert not (project / ".cursorrules").exists()
        assert manual.read_text(encoding="utf-8") == "Manual\n"

    assert runner.invoke(app, [*sync, "-t", "codex"]).exit_code == 0
    assert (project / "AGENTS.md").is_file()
    assert not (project / "GEMINI.md").exists()
    # Preserve the default behavior of updating non-conflicting targets.
    assert runner.invoke(app, ["sync", str(project)]).exit_code == 1
    assert (project / "GEMINI.md").is_file()


@pytest.mark.parametrize(
    "late_target",
    [
        "{extra_file: missing.txt}",
        "{path: ./AGENTS.md}",
        "{path: .agents/rules.md}",
        "{path: agentsync.yaml}",
        "{path: snippet.txt}",
        "{path: ../outside.md}",
    ],
)
def test_bad_late_target_leaves_first_target_intact(project: Path, late_target: str) -> None:
    (project / "snippet.txt").write_text("One\n", encoding="utf-8")
    (project / ".agents/rules.md").write_text("<!-- @include snippet.txt -->", encoding="utf-8")
    (project / "agentsync.yaml").write_text(
        f"targets:\n  codex: true\n  claude: {late_target}\n", encoding="utf-8"
    )
    result = runner.invoke(app, ["sync", str(project), "--force"])
    assert result.exit_code == 2
    assert not (project / "AGENTS.md").exists()
    assert (project / "snippet.txt").read_text(encoding="utf-8") == "One\n"


def test_json_status_excludes_rule_text_and_honors_target_filter(project: Path) -> None:
    private = "local draft contents"
    (project / "AGENTS.md").write_text(private, encoding="utf-8")
    status = ["status", str(project), "--json"]
    result = runner.invoke(app, status)
    assert result.exit_code == 1
    assert private not in result.stdout and "Shared" not in result.stdout
    report = json.loads(result.stdout)
    assert report["drifted"] is True
    assert report["summary"] == {"unmanaged": 1, "missing": 3}
    assert report["targets"][0] == {"name": "codex", "path": "AGENTS.md", "status": "unmanaged"}
    assert not (project / "GEMINI.md").exists()
    assert runner.invoke(app, ["sync", str(project), "-t", "gemini"]).exit_code == 0
    clean = runner.invoke(app, [*status, "-t", "gemini"])
    assert clean.exit_code == 0
    assert json.loads(clean.stdout)["summary"] == {"in-sync": 1}
    assert json.loads(clean.stdout)["drifted"] is False
    assert runner.invoke(app, [*status, "--show-diff"]).exit_code == 2


def test_nested_includes_watched_after_deletion_and_recreation(project: Path) -> None:
    (project / ".agents/rules.md").write_text("<!-- @include team.md -->", encoding="utf-8")
    (project / "team.md").write_text('<!-- @include "shared notes.txt" -->', encoding="utf-8")
    nested = project / "shared notes.txt"
    nested.write_text("Initial", encoding="utf-8")
    config = load_config(project)
    events = []
    actions = iter([None, "Edited", None, "Restored"])

    def load():
        update = next(actions)
        if update is not None:
            nested.write_text(update, encoding="utf-8")
        elif events:
            nested.unlink()
        return config

    watch_loop(project, load, lambda _, paths: events.append(paths), interval=0.001, max_cycles=3)
    assert events == [["shared notes.txt"]] * 3


def test_nested_include_audited_and_rendered_output_checked(project: Path) -> None:
    (project / ".agents/rules.md").write_text("<!-- @include team.md -->", encoding="utf-8")
    (project / "team.md").write_text("<!-- @include notes.txt -->", encoding="utf-8")
    token = "glpat-" + "AbCdEfGhIjKlMnOpQrSt12"
    (project / "notes.txt").write_text(token, encoding="utf-8")
    report = run_audit(project, load_config(project))
    assert any(item.location == "notes.txt:1" for item in report.findings)
    # A workspace exclusion must not silently allow publishing the included text.
    (project / ".agentsync-guardignore").write_text("notes.txt\n", encoding="utf-8")
    for args in ([], ["--dry-run"], ["--force"]):
        result = runner.invoke(app, ["sync", str(project), *args])
        assert result.exit_code == 1 and "BLOCKED" in result.stdout
        assert token not in result.stdout
        assert not (project / "AGENTS.md").exists()


def test_pull_arbitrary_file_checks_proposed_content_before_diff(project: Path) -> None:
    term = "project-alias-9876"
    (project / "draft.txt").write_text(term, encoding="utf-8")
    for args in ([], ["--dry-run"], ["--force"]):
        result = runner.invoke(app, ["pull", "draft.txt", str(project), "-s", term, *args])
        assert result.exit_code == 1 and "BLOCKED" in result.stdout
        assert term not in result.stdout
        assert (project / ".agents/rules.md").read_text(encoding="utf-8") == "Shared\n"


def test_pull_preserves_newer_source_unless_explicitly_forced(project: Path) -> None:
    assert runner.invoke(app, ["sync", str(project)]).exit_code == 0
    source = project / ".agents/rules.md"
    source.write_text("Local edits\n", encoding="utf-8")
    pull = ["pull", "AGENTS.md", str(project)]
    for options in ([], ["--dry-run"]):
        result = runner.invoke(app, [*pull, *options])
        assert result.exit_code == 1 and "CONFLICT" in result.stdout
        assert source.read_text(encoding="utf-8") == "Local edits\n"
    assert runner.invoke(app, [*pull, "--force"]).exit_code == 0
    assert source.read_text(encoding="utf-8") == "Shared\n"


@pytest.mark.parametrize(
    "body",
    ["<!-- @include shared.txt -->", "<!-- @only codex -->\nCodex only\n<!-- @endonly -->"],
)
def test_pull_will_not_flatten_modular_rules(project: Path, body: str) -> None:
    (project / "shared.txt").write_text("Shared\n", encoding="utf-8")
    source = project / ".agents/rules.md"
    source.write_text(body, encoding="utf-8")
    assert runner.invoke(app, ["sync", str(project)]).exit_code == 0
    result = runner.invoke(app, ["pull", "codex", str(project)])
    assert result.exit_code == 1 and "CONFLICT" in result.stdout
    assert source.read_text(encoding="utf-8") == body


def test_plain_pull_then_sync_needs_no_force(project: Path) -> None:
    sync = ["sync", str(project)]
    assert runner.invoke(app, sync).exit_code == 0
    target = project / "AGENTS.md"
    target.write_text(target.read_text(encoding="utf-8") + "Update\n", encoding="utf-8")
    assert runner.invoke(app, ["pull", "codex", str(project)]).exit_code == 0
    assert runner.invoke(app, sync).exit_code == 0
    assert "Update" in (project / "CLAUDE.md").read_text(encoding="utf-8")
    assert runner.invoke(app, ["status", str(project)]).exit_code == 0


@pytest.mark.parametrize("command", ["sync", "watch"])
def test_force_and_abort_are_exclusive(project: Path, command: str) -> None:
    result = runner.invoke(app, [command, str(project), "--force", "--abort-on-conflict"])
    assert result.exit_code == 2
    assert not (project / "AGENTS.md").exists()


def test_watch_recovers_after_blocked_save_and_conflict(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (project / ".agents/rules.md").write_text("<!-- @include draft.txt -->", encoding="utf-8")
    (project / ".agentsync-guardignore").write_text("draft.txt\n", encoding="utf-8")
    draft = project / "draft.txt"
    draft.write_text("Before", encoding="utf-8")
    manual = project / "CLAUDE.md"
    output = project / "AGENTS.md"
    token = "glpat-" + "AbCdEfGhIjKlMnOpQrSt12"
    saves = iter([token, "Conflict", "After", None])

    def save(_interval: float) -> None:
        text = next(saves)
        if text is None:
            raise KeyboardInterrupt
        assert not output.exists()
        if text == "Conflict":
            manual.write_text("Local", encoding="utf-8")
        if text == "After":
            manual.unlink()
        draft.write_text(text, encoding="utf-8")

    monkeypatch.setattr("agentsync_guard.watcher.time.sleep", save)
    result = runner.invoke(app, ["watch", str(project), "--abort-on-conflict"])
    assert result.exit_code == 0
    assert "BLOCKED" in result.stdout and "CONFLICT" in result.stdout
    assert token not in result.stdout
    assert "After" in output.read_text(encoding="utf-8")


def test_doctor_and_status_return_json_on_bad_inputs(project: Path) -> None:
    (project / ".agents/rules.md").write_text("<!-- @include missing.txt -->", encoding="utf-8")
    result = runner.invoke(app, ["doctor", str(project), "--json"])
    assert result.exit_code == 1
    checks = json.loads(result.stdout)["checks"]
    assert any(c["area"] == "rules-sync" and c["status"] == "FAIL" for c in checks)
    (project / "agentsync.yaml").write_text("private-draft: [\n", encoding="utf-8")
    result = runner.invoke(app, ["status", str(project), "--json"])
    assert result.exit_code == 2
    assert "error" in json.loads(result.stdout)
    assert "private-draft" not in result.stdout


@pytest.mark.parametrize("overlay", ["header: Extra", "extra_file: extra.txt"])
def test_pull_by_path_respects_target_overlays(project: Path, overlay: str) -> None:
    (project / "agentsync.yaml").write_text(f"targets:\n  codex:\n    {overlay}", encoding="utf-8")
    (project / "extra.txt").write_text("Extra", encoding="utf-8")
    assert runner.invoke(app, ["sync", str(project)]).exit_code == 0
    result = runner.invoke(app, ["pull", "AGENTS.md", str(project)])
    assert result.exit_code == 1 and "CONFLICT" in result.stdout
    assert (project / ".agents/rules.md").read_text(encoding="utf-8") == "Shared\n"


def test_target_changed_during_audit_cancels_batch(project: Path) -> None:
    def edit_during_check(_proposed: dict[Path, str]) -> None:
        (project / "CLAUDE.md").write_text("Just edited", encoding="utf-8")

    with pytest.raises(ConfigError, match="changed during sync"):
        sync_rules(project, load_config(project), check=edit_during_check)
    assert not (project / "AGENTS.md").exists()
    assert (project / "CLAUDE.md").read_text(encoding="utf-8") == "Just edited"


def test_replace_error_keeps_original_and_cleans_temp(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = load_config(project)
    sync_rules(project, config)
    before = {p: p.read_bytes() for p in project.iterdir() if p.is_file()}
    (project / ".agents/rules.md").write_text("New rules", encoding="utf-8")

    def reject_replace(_src: Path, _dst: Path) -> None:
        raise PermissionError

    monkeypatch.setattr(Path, "replace", reject_replace)
    with pytest.raises(ConfigError, match="Could not write"):
        sync_rules(project, config)
    assert {p: p.read_bytes() for p in project.iterdir() if p.is_file()} == before
