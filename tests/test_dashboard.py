"""Exercise the local web workflow using real temporary files and loopback HTTP."""

from __future__ import annotations

import json
from collections.abc import Iterator
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread

import pytest
from typer.testing import CliRunner

from agentsync_guard.cli import app
from agentsync_guard.config import ConfigError
from agentsync_guard.dashboard import DashboardError, create_demo, workspace
from agentsync_guard.web import DashboardServer


@pytest.fixture
def project(tmp_path: Path) -> Path:
    create_demo(tmp_path)
    return tmp_path


def _draft(root: Path, *targets: str) -> dict:
    state = workspace(root, "state", {})
    return {
        "revision": state["revision"],
        "text": state["text"] + "- 新规则\n",
        "targets": list(targets),
    }


def _preview(root: Path, draft: dict) -> dict:
    review = workspace(root, "preview", draft)
    draft["ticket"] = review["ticket"]
    return review


def test_preview_and_sync_only_selected_targets(project: Path) -> None:
    draft = _draft(project, "claude", "windsurf")
    changes = _preview(project, draft)
    assert [f["path"] for f in changes["files"]] == [
        ".agents/rules.md",
        "CLAUDE.md",
        ".windsurfrules",
    ]
    assert all("新规则" in f["diff"] for f in changes["files"])
    assert not changes["conflicts"] and not changes["audit"]["blocked"]
    assert not (project / ".windsurfrules").exists()
    assert "新规则" not in (project / ".agents/rules.md").read_text(encoding="utf-8")
    assert workspace(project, "apply", draft)["written"] == 3
    assert "新规则" in (project / ".windsurfrules").read_text(encoding="utf-8")
    assert "新规则" not in (project / "AGENTS.md").read_text(encoding="utf-8")
    with pytest.raises(DashboardError, match="stale"):
        workspace(project, "apply", draft)


def test_no_final_newline_diff_keeps_edits_separate(project: Path) -> None:
    (project / ".agents/rules.md").write_text("before", encoding="utf-8")
    draft = _draft(project)
    draft["text"] = "after"
    diff = _preview(project, draft)["files"][0]["diff"]
    assert "-before\n" in diff and "\n+after\n" in diff


def test_save_only_preserves_targets_and_yaml(project: Path) -> None:
    before = {p: p.read_bytes() for p in project.iterdir() if p.is_file()}
    draft = _draft(project)
    draft["text"] = draft["text"].replace("\n", "\r\n")
    assert len(_preview(project, draft)["files"]) == 1
    assert workspace(project, "apply", draft) == {"written": 1}
    assert before == {p: p.read_bytes() for p in project.iterdir() if p.is_file()}
    assert b"\r" not in (project / ".agents/rules.md").read_bytes()


@pytest.mark.parametrize("targets", [["not-configured"], ["codex", "codex"], [3], "codex", None])
def test_rejects_invalid_selection(project: Path, targets: object) -> None:
    draft = _draft(project)
    draft["targets"] = targets
    with pytest.raises(DashboardError, match="invalid"):
        workspace(project, "preview", draft)


def test_rejects_disabled_target_and_outside_include(project: Path) -> None:
    (project / "agentsync.yaml").write_text(
        "targets:\n  codex: false\n  gemini: true\n", encoding="utf-8"
    )
    draft = _draft(project, "codex")
    with pytest.raises(DashboardError, match="invalid"):
        workspace(project, "preview", draft)
    draft.update(targets=["gemini"], text="<!-- @include ../outside.md -->")
    with pytest.raises(ConfigError, match="escapes"):
        workspace(project, "preview", draft)


@pytest.mark.parametrize("changed", ["draft", "source", "target", "include", "selection", "config"])
def test_stale_review_does_not_write(project: Path, changed: str) -> None:
    included = project / "snippet.txt"
    included.write_text("Original", encoding="utf-8")
    draft = _draft(project, "codex")
    draft["text"] += "<!-- @include snippet.txt -->\n"
    _preview(project, draft)
    if changed == "draft":
        draft["text"] += "Changed"
    elif changed == "source":
        (project / ".agents/rules.md").write_text("Source changed", encoding="utf-8")
    elif changed == "target":
        (project / "AGENTS.md").write_text("Local file", encoding="utf-8")
    elif changed == "include":
        included.write_text("Other", encoding="utf-8")
    elif changed == "selection":
        draft["targets"] = ["gemini"]
    elif changed == "config":
        (project / "agentsync.yaml").write_text("targets:\n  codex: true\n", encoding="utf-8")
    with pytest.raises(DashboardError, match="stale"):
        workspace(project, "apply", draft)
    assert "新规则" not in (project / ".agents/rules.md").read_text(encoding="utf-8")


def test_cannot_apply_without_preview_or_overwrite_conflict(project: Path) -> None:
    draft = _draft(project, "windsurf", "codex")
    with pytest.raises(DashboardError, match="stale"):
        workspace(project, "apply", draft)
    (project / "AGENTS.md").write_text("Manual", encoding="utf-8")
    assert _preview(project, draft)["conflicts"]
    draft["force"] = True
    with pytest.raises(DashboardError, match="blocked"):
        workspace(project, "apply", draft)
    assert (project / "AGENTS.md").read_text(encoding="utf-8") == "Manual"
    assert not (project / ".windsurfrules").exists()


def test_privacy_check_suppresses_diffs_and_blocks_writes(project: Path) -> None:
    token = "glpat-" + "AbCdEfGhIjKlMnOpQrSt12"
    draft = _draft(project, "codex")
    draft["text"] += token
    review = _preview(project, draft)
    assert review["audit"]["blocked"]
    assert token not in json.dumps(review)
    assert not any(f["diff"] for f in review["files"])
    with pytest.raises(DashboardError, match="blocked"):
        workspace(project, "apply", draft)
    assert token not in (project / ".agents/rules.md").read_text(encoding="utf-8")
    (project / "notes.txt").write_text(token, encoding="utf-8")
    audit = workspace(project, "audit", {})
    assert audit["counts"]["high"] >= 1
    assert token not in json.dumps(audit)
    assert str(project) not in str(audit)


@pytest.fixture
def server(project: Path) -> Iterator[DashboardServer]:
    with DashboardServer(project, demo=True) as httpd:
        worker = Thread(target=httpd.serve_forever, args=(0.02,), daemon=True)
        worker.start()
        try:
            yield httpd
        finally:
            httpd.shutdown()
            worker.join(timeout=3)


def _request(server: DashboardServer, path: str, method: str = "GET", **headers: str):
    client = HTTPConnection(server.host, timeout=5)
    try:
        client.request(method, path, body=b"{}" if method == "POST" else None, headers=headers)
        response = client.getresponse()
        assert response.getheader("Cache-Control") == "no-store"
        return response.status, response.read()
    finally:
        client.close()


def test_http_only_serves_bundled_assets(server: DashboardServer) -> None:
    assert server.server_address[0] == "127.0.0.1"
    for path in ["/", "/logo.svg", "/dashboard.css", "/dashboard.js"]:
        status, body = _request(server, path)
        assert status == 200 and body
        assert server.token.encode() not in body
        assert b"Orbit Studio" not in body
    for path in ["/api/state", "/agentsync.yaml", "/.agents/rules.md", "/../dashboard.py"]:
        assert _request(server, path)[0] == 404


def test_http_requires_launch_token_host_and_origin(server: DashboardServer) -> None:
    headers = {
        "X-Agentsync-Token": server.token,
        "Origin": server.origin,
        "Content-Type": "application/json",
    }
    status, data = _request(server, "/api/state", "POST", **headers)
    assert status == 200 and json.loads(data)["demo"]
    for invalid in [{"Origin": "null"}, {"X-Agentsync-Token": ""}, {"Host": "example.org"}]:
        assert _request(server, "/api/state", "POST", **(headers | invalid))[0] == 403
    assert _request(server, "/api/unknown", "POST", **headers)[0] == 404
    headers["Content-Type"] = "text/plain"
    assert _request(server, "/api/state", "POST", **headers)[0] == 400


def test_cli_demo_is_temporary_and_never_opens_browser(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    roots = []

    def record(server: DashboardServer) -> None:
        assert server.demo and (server.root / "AGENTS.md").exists()
        roots.append(server.root)

    monkeypatch.setattr(DashboardServer, "serve_forever", record)
    monkeypatch.setattr("webbrowser.open", lambda _: pytest.fail("unexpected browser launch"))
    runner = CliRunner()
    args = ["web", str(tmp_path), "--no-open"]
    assert runner.invoke(app, args).exit_code == 2
    result = runner.invoke(app, [*args, "--demo"])
    assert result.exit_code == 0 and "http://127.0.0.1:" in result.stdout
    assert len(roots) == 1 and not roots[0].exists()
    assert not list(tmp_path.iterdir())
