"""Local workspace operations shared by the dashboard HTTP endpoints."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from agentsync_guard.audit import run_audit
from agentsync_guard.config import AppConfig, ConfigError, load_config, resolve_safe_relative_path
from agentsync_guard.models import AuditReport, Severity, SyncResult
from agentsync_guard.rules import (
    _apply_plans,
    _load_source_body,
    _plan_targets,
    _TargetPlan,
    inspect_status,
    make_unified_diff,
    normalize_newlines,
    sync_rules,
)
from agentsync_guard.templates import build_config_yaml

MAX_SOURCE = 512_000
MAX_DIFF = 200_000


class DashboardError(Exception):
    """A short UI error code. Never put file contents into HTTP errors."""


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False).encode()).hexdigest()


def _report(report: AuditReport, config: AppConfig) -> dict:
    # Exclude excerpts, absolute roots, commit identities and raw error messages.
    return {
        "files": len(report.scanned_files),
        "commits": report.scanned_commits,
        "counts": {s.value: report.count_by_severity(s) for s in Severity},
        "blocked": report.exceeds_threshold(config.audit.block_sync_on or Severity.HIGH)
        or bool(report.errors),
        "errors": len(report.errors),
        "findings": [
            {
                "severity": f.severity.value,
                "rule": f.rule,
                "location": f.location,
                "category": f.category,
            }
            for f in report.findings[:200]
        ],
    }


def _load(root: Path) -> tuple[AppConfig, str, str]:
    config = load_config(root)
    source = _load_source_body(root, config)
    if len(source.encode()) > MAX_SOURCE:
        raise DashboardError("tooLarge")
    return config, source, _digest([repr(config), source])


def _target(item: SyncResult) -> dict:
    return {"name": item.name, "path": item.path, "status": item.status}


def _preview_entry(plan: _TargetPlan, blocked: bool) -> dict:
    diff = plan.result.diff
    return {
        **_target(plan.result),
        "diff": "" if blocked else diff[:MAX_DIFF],
        "truncated": len(diff) > MAX_DIFF,
    }


def workspace(root: Path, action: str, data: dict, *, demo: bool = False) -> dict:
    """Handle a single request. Only the server chooses the workspace and file paths."""
    config, original, revision = _load(root)
    if action == "audit":
        return _report(run_audit(root, config, scan_all=True), config)
    if action == "state":
        results = inspect_status(root, config, include_diff=False)
        return {
            "project": "orbit-studio" if demo else root.name,
            "demo": demo,
            "source": config.source,
            "text": original,
            "revision": revision,
            "targets": [_target(result) for result in results if result.status != "skipped"],
            "audit": _report(run_audit(root, config, scan_history=False), config),
        }

    if action not in {"preview", "apply"}:
        raise DashboardError("invalid")
    if data.get("revision") != revision:
        raise DashboardError("stale")
    text, names = data.get("text"), data.get("targets")
    if not isinstance(text, str) or not text.strip() or "\x00" in text:
        raise DashboardError("empty")
    if len(text.encode()) > MAX_SOURCE:
        raise DashboardError("tooLarge")
    draft = normalize_newlines(text)
    allowed = {t.name for t in config.targets if t.enabled}
    if not isinstance(names, list) or any(
        not isinstance(n, str) or n not in allowed for n in names
    ):
        raise DashboardError("invalid")
    if len(names) != len(set(names)) or (not names and draft == original):
        raise DashboardError("invalid")
    if any(
        sum(t.name.strip().lower() == n.strip().lower() for t in config.targets) != 1
        for n in names
    ):
        raise DashboardError("invalid")

    source = resolve_safe_relative_path(root, config.source, "source")
    if config.config_path and source == config.config_path.resolve():
        raise ConfigError("Source must be separate from the configuration.")
    # Validate includes even when saving only the source. An empty selection
    # must never fall through to the CLI's default of syncing every target.
    plans = _plan_targets(root, config, names or None, include_diff=True, source_body=draft)
    if not names:
        plans = []
    if draft != original:
        result = SyncResult(
            "source", config.source, "outdated", make_unified_diff(original, draft, config.source)
        )
        plans.insert(0, _TargetPlan(result, source, original, draft))

    proposed = {p.path: p.rendered for p in plans if p.path is not None}
    audit = _report(run_audit(root, config, proposed_rules=proposed), config)
    conflicts = any(p.result.status in ("modified", "unmanaged") for p in plans)
    blocked = audit["blocked"]
    truncated = any(len(p.result.diff) > MAX_DIFF for p in plans)
    ticket = _digest(
        [
            revision,
            names,
            draft,
            [(str(p.path), p.existing, p.rendered) for p in plans],
            audit,
        ]
    )
    if action == "preview":
        return {
            "files": [_preview_entry(p, blocked) for p in plans],
            "ticket": ticket,
            "audit": audit,
            "conflicts": conflicts,
            "truncated": truncated,
        }

    if ticket != data.get("ticket") or _load(root)[2] != revision:
        raise DashboardError("stale")
    if conflicts or blocked or truncated:
        raise DashboardError("blocked")
    results = _apply_plans(plans)
    return {"written": sum(r.status in {"created", "updated"} for r in results)}


def create_demo(root: Path) -> None:
    """Populate only a new disposable directory, with real drift for the preview."""
    presets = ["codex", "claude", "gemini", "cursor", "copilot", "windsurf"]
    (root / "agentsync.yaml").write_text(build_config_yaml(presets), encoding="utf-8")
    (root / ".gitignore").write_text(
        ".env\n*.pem\n*.key\ncredentials.json\nauth.json\ntoken.json\n.codex/\n",
        encoding="utf-8",
    )
    source = root / ".agents/rules.md"
    source.parent.mkdir()
    body = """# Orbit Studio

## Project conventions
- Use TypeScript in strict mode.
- Keep components small and composable.
- Follow the existing folder structure.

## Testing
- Run unit tests before each commit.
- Cover edge cases with focused tests.

## Privacy
- Keep credentials in environment variables.
- Use relative paths in shared documentation.
"""
    config = load_config(root)
    source.write_text(body.split("\n## Privacy")[0], encoding="utf-8")
    sync_rules(root, config, only_targets=["claude", "cursor"])
    source.write_text(body, encoding="utf-8")
    sync_rules(root, config, only_targets=["codex", "gemini", "copilot"])
