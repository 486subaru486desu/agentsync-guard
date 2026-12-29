"""Local MCP configuration validator (syntax, commands, hardcoded secrets, and paths)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from agentsync_guard.audit import _scan_line
from agentsync_guard.config import AppConfig
from agentsync_guard.models import AuditReport, Finding, Severity

DEFAULT_MCP_CONFIG_PATHS: tuple[str, ...] = (
    ".mcp.json",
    ".cursor/mcp.json",
    ".vscode/mcp.json",
    ".gemini/settings.json",
    "claude_desktop_config.json",
)

_ENV_REF_MARKERS = ("${", "$env:", "{{", "<", ">")


def _looks_like_env_ref(value: str) -> bool:
    stripped = value.strip()
    if stripped.startswith("$") and len(stripped) > 1 and " " not in stripped:
        return True
    return any(marker in stripped for marker in _ENV_REF_MARKERS)


def _extract_servers_map(data: Any) -> dict[str, Any] | None:
    if not isinstance(data, dict):
        return None
    for key in ("mcpServers", "servers"):
        value = data.get(key)
        if isinstance(value, dict):
            return value
    return None


def _check_command(command: str, server_name: str, rel_path: str) -> Finding | None:
    cmd = command.strip()
    if not cmd:
        return Finding(
            category="mcp-command",
            severity=Severity.HIGH,
            source="mcp-config",
            location=f"{rel_path}:{server_name}",
            rule="empty-mcp-command",
            excerpt="(empty)",
            recommendation="Specify a valid executable command or absolute path.",
        )

    if _looks_like_env_ref(cmd):
        return None

    candidate = Path(cmd)
    if candidate.is_absolute() or "/" in cmd or "\\" in cmd:
        if not candidate.exists():
            return Finding(
                category="mcp-command",
                severity=Severity.HIGH,
                source="mcp-config",
                location=f"{rel_path}:{server_name}",
                rule="missing-mcp-executable",
                excerpt=cmd,
                recommendation=(
                    "Verify the executable path exists on this machine, or switch to a "
                    "command resolved from PATH."
                ),
            )
        return None

    if shutil.which(cmd) is None:
        return Finding(
            category="mcp-command",
            severity=Severity.MEDIUM,
            source="mcp-config",
            location=f"{rel_path}:{server_name}",
            rule="command-not-in-path",
            excerpt=cmd,
            recommendation=(
                f"Install '{cmd}' or verify it is available in PATH before launching MCP servers."
            ),
        )
    return None


def _scan_mcp_value(
    value: Any,
    *,
    rel_path: str,
    key_path: str,
    sensitive_terms: list[str],
    allowed_paths: list[str],
) -> list[Finding]:
    findings: list[Finding] = []
    if isinstance(value, str):
        if _looks_like_env_ref(value):
            return findings
        # Combine key name and value so generic secret assignments can trigger properly.
        leaf_key = key_path.rsplit(".", 1)[-1]
        synthetic_line = f"{leaf_key}={value}" if leaf_key else value
        line_findings = _scan_line(
            synthetic_line,
            source="mcp-config",
            location=f"{rel_path}:{key_path}",
            sensitive_terms=sensitive_terms,
            allowed_paths=allowed_paths,
        )
        findings.extend(line_findings)
    elif isinstance(value, dict):
        for k, v in value.items():
            child_path = f"{key_path}.{k}" if key_path else str(k)
            findings.extend(
                _scan_mcp_value(
                    v,
                    rel_path=rel_path,
                    key_path=child_path,
                    sensitive_terms=sensitive_terms,
                    allowed_paths=allowed_paths,
                )
            )
    elif isinstance(value, list):
        for idx, item in enumerate(value):
            findings.extend(
                _scan_mcp_value(
                    item,
                    rel_path=rel_path,
                    key_path=f"{key_path}[{idx}]",
                    sensitive_terms=sensitive_terms,
                    allowed_paths=allowed_paths,
                )
            )
    return findings


def discover_mcp_configs(root: Path, explicit_files: list[Path] | None = None) -> list[Path]:
    """Locate MCP configuration JSON files inside ``root`` (or use explicit paths)."""
    if explicit_files:
        return [p if p.is_absolute() else root / p for p in explicit_files]
    found: list[Path] = []
    for rel in DEFAULT_MCP_CONFIG_PATHS:
        candidate = root / rel
        if candidate.is_file():
            found.append(candidate)
    return found


def run_mcp_audit(
    root: Path,
    config: AppConfig,
    *,
    explicit_files: list[Path] | None = None,
    extra_sensitive_terms: list[str] | None = None,
    check_commands: bool = True,
) -> AuditReport:
    """Validate project MCP JSON files for syntax errors, missing binaries, and leaks."""
    root_resolved = root.resolve()
    report = AuditReport(root=str(root_resolved), is_git_repo=False, mode="mcp-audit")
    sensitive_terms = list(
        dict.fromkeys([*config.audit.sensitive_terms, *(extra_sensitive_terms or [])])
    )
    targets = discover_mcp_configs(root_resolved, explicit_files)
    findings: list[Finding] = []

    for file_path in targets:
        try:
            rel_path = file_path.resolve().relative_to(root_resolved).as_posix()
        except ValueError:
            rel_path = str(file_path)

        if not file_path.is_file():
            report.errors.append(f"MCP config file not found: {file_path}")
            continue

        report.scanned_files.append(rel_path)
        try:
            raw_text = file_path.read_text(encoding="utf-8-sig")
        except OSError as exc:
            report.errors.append(f"Could not read {rel_path}: {exc}")
            continue

        try:
            data = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            findings.append(
                Finding(
                    category="mcp-syntax",
                    severity=Severity.HIGH,
                    source="mcp-config",
                    location=f"{rel_path}:{exc.lineno}",
                    rule="invalid-json",
                    excerpt=f"line {exc.lineno}, col {exc.colno}: {exc.msg}",
                    recommendation=(
                        "Fix the JSON syntax error (check trailing commas, missing quotes, "
                        "or unescaped Windows backslashes like C:\\\\path)."
                    ),
                    line=exc.lineno,
                )
            )
            continue

        servers = _extract_servers_map(data)
        if servers is None:
            if rel_path.endswith("settings.json"):
                continue
            findings.append(
                Finding(
                    category="mcp-schema",
                    severity=Severity.LOW,
                    source="mcp-config",
                    location=rel_path,
                    rule="missing-mcp-servers-key",
                    excerpt="Expected 'mcpServers' or 'servers' object",
                    recommendation="Verify this file defines an 'mcpServers' or 'servers' mapping.",
                )
            )
            continue

        for server_name, server_cfg in servers.items():
            if not isinstance(server_cfg, dict):
                findings.append(
                    Finding(
                        category="mcp-schema",
                        severity=Severity.MEDIUM,
                        source="mcp-config",
                        location=f"{rel_path}:{server_name}",
                        rule="invalid-server-entry",
                        excerpt="Server definition must be a JSON object",
                        recommendation="Replace this entry with a valid MCP server config object.",
                    )
                )
                continue

            cmd_value = server_cfg.get("command")
            if check_commands and isinstance(cmd_value, str):
                cmd_finding = _check_command(cmd_value, server_name, rel_path)
                if cmd_finding is not None:
                    findings.append(cmd_finding)

            findings.extend(
                _scan_mcp_value(
                    server_cfg,
                    rel_path=rel_path,
                    key_path=server_name,
                    sensitive_terms=sensitive_terms,
                    allowed_paths=config.audit.allowed_paths,
                )
            )

    findings.sort(key=lambda item: (-item.severity.rank, item.category, item.location, item.rule))
    report.findings = findings
    if any(item.category == "secret" for item in findings):
        report.suggestions.append(
            "Move hardcoded MCP credentials into environment variables and reference them "
            "with ${ENV_VAR}."
        )
    if any(item.category == "local-path" for item in findings):
        report.suggestions.append(
            "Replace machine-specific paths with relative paths or environment variables."
        )
    if any(item.category == "mcp-command" for item in findings):
        report.suggestions.append(
            "Check that every MCP server executable exists or is available on PATH."
        )
    return report
