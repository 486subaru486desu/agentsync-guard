"""Baseline snapshot helpers so CI only fails on newly introduced findings."""

from __future__ import annotations

import json
from pathlib import Path

from agentsync_guard import __version__
from agentsync_guard.config import ConfigError
from agentsync_guard.models import AuditReport

BASELINE_SCHEMA_VERSION = 1


def write_baseline(report: AuditReport, path: Path) -> int:
    """Persist redacted finding fingerprints from ``report`` to a JSON baseline file."""
    entries_by_fp: dict[str, dict[str, str]] = {}
    for item in report.findings:
        fp = item.fingerprint()
        if fp not in entries_by_fp:
            entries_by_fp[fp] = {
                "fingerprint": fp,
                "category": item.category,
                "rule": item.rule,
                "location": item.location,
                "excerpt": item.excerpt,
            }

    payload = {
        "version": BASELINE_SCHEMA_VERSION,
        "generated_by": f"agentsync-guard {__version__}",
        "fingerprints": sorted(entries_by_fp.keys()),
        "entries": [entries_by_fp[key] for key in sorted(entries_by_fp.keys())],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    return len(entries_by_fp)


def load_baseline(path: Path) -> set[str]:
    """Load accepted finding fingerprints from a baseline JSON file."""
    if not path.is_file():
        raise ConfigError(f"Baseline file not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(f"Failed to read baseline file {path}: {exc}") from exc

    if not isinstance(data, dict):
        raise ConfigError(f"Baseline file {path} must contain a JSON object.")
    version = data.get("version", 1)
    if version != BASELINE_SCHEMA_VERSION:
        raise ConfigError(f"Unsupported baseline version '{version}'. Expected 1.")

    fps = data.get("fingerprints")
    if not isinstance(fps, list) or not all(isinstance(item, str) for item in fps):
        raise ConfigError(f"Baseline file {path} must contain a string list 'fingerprints'.")
    return {item.strip().lower() for item in fps if item.strip()}


def apply_baseline(report: AuditReport, fingerprints: set[str]) -> AuditReport:
    """Filter findings already present in ``fingerprints`` and record suppression count."""
    if not fingerprints:
        return report
    kept = []
    suppressed = 0
    for item in report.findings:
        if item.fingerprint().lower() in fingerprints:
            suppressed += 1
        else:
            kept.append(item)
    return AuditReport(
        root=report.root,
        is_git_repo=report.is_git_repo,
        scanned_files=list(report.scanned_files),
        scanned_commits=report.scanned_commits,
        findings=kept,
        suggestions=list(report.suggestions),
        errors=list(report.errors),
        suppressed_count=report.suppressed_count + suppressed,
        mode=report.mode,
    )
