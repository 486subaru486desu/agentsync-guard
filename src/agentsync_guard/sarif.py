"""SARIF 2.1.0 serializer for GitHub Code Scanning and CI security integrations."""

from __future__ import annotations

import json
from typing import Any

from agentsync_guard import __version__
from agentsync_guard.models import AuditReport, Finding, Severity

SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
REPO_URL = "https://github.com/486subaru486desu/agentsync-guard"


def _sarif_level(severity: Severity) -> str:
    return {
        Severity.HIGH: "error",
        Severity.MEDIUM: "warning",
        Severity.LOW: "note",
    }[severity]


def _extract_artifact_location(item: Finding) -> tuple[str, int | None]:
    if item.category == "git-email":
        return ".git", None
    raw = item.location
    if item.source == "git-history" and item.commit and raw.startswith(f"{item.commit}:"):
        raw = raw[len(item.commit) + 1 :]
    if item.line is not None and raw.endswith(f":{item.line}"):
        raw = raw[: -(len(str(item.line)) + 1)]
    uri = raw.replace("\\", "/") or "."
    return uri, item.line


def report_to_sarif(report: AuditReport) -> dict[str, Any]:
    """Convert an ``AuditReport`` into a valid SARIF 2.1.0 document dict."""
    rules_by_id: dict[str, dict[str, Any]] = {}
    results: list[dict[str, Any]] = []

    for item in report.findings:
        rule_id = f"{item.category}/{item.rule}"
        if rule_id not in rules_by_id:
            rules_by_id[rule_id] = {
                "id": rule_id,
                "name": item.rule,
                "shortDescription": {"text": f"{item.category}: {item.rule}"},
                "help": {"text": item.recommendation},
                "defaultConfiguration": {"level": _sarif_level(item.severity)},
            }

        uri, line_num = _extract_artifact_location(item)
        location_obj: dict[str, Any] = {
            "artifactLocation": {"uri": uri},
        }
        if line_num is not None and line_num >= 1:
            location_obj["region"] = {"startLine": line_num}

        commit_note = f" (commit {item.commit})" if item.commit and item.commit != "staged" else ""
        results.append(
            {
                "ruleId": rule_id,
                "level": _sarif_level(item.severity),
                "message": {
                    "text": f"{item.rule} detected: {item.excerpt}{commit_note}. "
                    f"{item.recommendation}"
                },
                "locations": [{"physicalLocation": location_obj}],
                "partialFingerprints": {
                    "agentsyncGuardFingerprint": item.fingerprint(),
                },
            }
        )

    return {
        "$schema": SARIF_SCHEMA,
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "agentsync-guard",
                        "version": __version__,
                        "informationUri": REPO_URL,
                        "rules": list(rules_by_id.values()),
                    }
                },
                "results": results,
            }
        ],
    }


def render_sarif_json(report: AuditReport) -> str:
    """Serialize ``report`` to pretty-printed SARIF 2.1.0 JSON."""
    return json.dumps(report_to_sarif(report), indent=2, ensure_ascii=False) + "\n"
