"""Configuration schema, built-in presets, defaults, and safe loader for ``agentsync.yaml``."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from agentsync_guard.models import Severity

DEFAULT_CONFIG_NAME = "agentsync.yaml"
FALLBACK_CONFIG_NAMES = ("agentsync.yaml", "agentsync.yml")


class ConfigError(ValueError):
    """Raised when agentsync.yaml is invalid or contains unsafe paths."""


@dataclass(frozen=True)
class PresetSpec:
    """Built-in target definition for a supported AI coding assistant."""

    path: str
    frontmatter: str | None = None


CURSOR_MDC_FRONTMATTER = (
    "description: Shared AI coding rules managed by agentsync-guard\n"
    "alwaysApply: true"
)

BUILTIN_PRESETS: dict[str, PresetSpec] = {
    "codex": PresetSpec(path="AGENTS.md"),
    "gemini": PresetSpec(path="GEMINI.md"),
    "claude": PresetSpec(path="CLAUDE.md"),
    "cursor": PresetSpec(path=".cursorrules"),
    "copilot": PresetSpec(path=".github/copilot-instructions.md"),
    "windsurf": PresetSpec(path=".windsurfrules"),
    "cursor-mdc": PresetSpec(
        path=".cursor/rules/agentsync.mdc",
        frontmatter=CURSOR_MDC_FRONTMATTER,
    ),
    "cline": PresetSpec(path=".clinerules"),
    "opencode": PresetSpec(path="OPENCODE.md"),
    "roo": PresetSpec(path=".roorules"),
    "aider": PresetSpec(path="CONVENTIONS.md"),
}

DEFAULT_ENABLED_PRESETS: tuple[str, ...] = ("codex", "gemini", "claude", "cursor")


@dataclass(frozen=True)
class TargetConfig:
    """Output rule file configuration for one AI coding assistant."""

    name: str
    path: str
    enabled: bool = True
    extra_file: str | None = None
    header: str | None = None
    frontmatter: str | None = None


@dataclass(frozen=True)
class AuditConfig:
    """Privacy audit configuration."""

    scan_git_history: bool = True
    check_gitignore: bool = True
    block_sync_on: Severity | None = Severity.HIGH
    sensitive_terms: list[str] = field(default_factory=list)
    allowed_emails: list[str] = field(default_factory=list)
    allowed_paths: list[str] = field(default_factory=list)
    ignore_paths: list[str] = field(default_factory=list)
    extra_gitignore_patterns: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class AppConfig:
    """Complete agentsync-guard project configuration."""

    version: int = 1
    source: str = ".agents/rules.md"
    targets: list[TargetConfig] = field(default_factory=list)
    audit: AuditConfig = field(default_factory=AuditConfig)
    config_path: Path | None = None


def default_targets() -> list[TargetConfig]:
    """Return built-in default enabled rule targets."""
    result: list[TargetConfig] = []
    for name in DEFAULT_ENABLED_PRESETS:
        spec = BUILTIN_PRESETS[name]
        result.append(TargetConfig(name=name, path=spec.path, frontmatter=spec.frontmatter))
    return result


def parse_severity_or_none(value: Any, field_name: str = "severity") -> Severity | None:
    """Parse a severity setting accepting ``high``, ``medium``, ``low``, or ``none``."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise ConfigError(f"Invalid {field_name}: expected string or none, got boolean.")
    text = str(value).strip().lower()
    if text in ("none", "off", "false", "disabled", ""):
        return None
    try:
        return Severity(text)
    except ValueError as exc:
        raise ConfigError(
            f"Invalid {field_name} '{value}'. Expected one of: high, medium, low, none."
        ) from exc


def resolve_safe_relative_path(root: Path, rel_path: str, label: str) -> Path:
    """Resolve a relative path and verify it stays inside ``root``."""
    raw = rel_path.strip()
    if not raw:
        raise ConfigError(f"{label} cannot be empty.")
    candidate = Path(raw)
    if candidate.is_absolute():
        raise ConfigError(f"{label} must be a relative path inside the project: {rel_path}")
    root_resolved = root.resolve()
    resolved = (root_resolved / candidate).resolve()
    try:
        resolved.relative_to(root_resolved)
    except ValueError as exc:
        raise ConfigError(f"{label} escapes the project root: {rel_path}") from exc
    return resolved


def find_config_path(root: Path, explicit_path: Path | None = None) -> Path | None:
    """Locate the configuration file relative to ``root``."""
    if explicit_path is not None:
        path = explicit_path if explicit_path.is_absolute() else root / explicit_path
        if not path.is_file():
            raise ConfigError(f"Config file not found: {path}")
        return path
    for name in FALLBACK_CONFIG_NAMES:
        candidate = root / name
        if candidate.is_file():
            return candidate
    return None


def _as_str_list(value: Any, field_name: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ConfigError(f"{field_name} must be a list of strings.")
    result: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise ConfigError(f"Each entry in {field_name} must be a string.")
        stripped = item.strip()
        if stripped:
            result.append(stripped)
    return result


def _as_bool(value: Any, default: bool, field_name: str) -> bool:
    if value is None:
        return default
    if not isinstance(value, bool):
        raise ConfigError(f"{field_name} must be a boolean.")
    return value


def _parse_targets(raw_targets: Any) -> list[TargetConfig]:
    if raw_targets is None:
        return default_targets()
    if not isinstance(raw_targets, dict):
        raise ConfigError("'targets' must be a mapping of target name to settings.")

    parsed: list[TargetConfig] = []
    for name, value in raw_targets.items():
        if not isinstance(name, str) or not name.strip():
            raise ConfigError("Target names must be non-empty strings.")
        target_name = name.strip()
        preset = BUILTIN_PRESETS.get(target_name.lower())
        if isinstance(value, bool):
            if preset is None:
                raise ConfigError(
                    f"Target '{target_name}' uses boolean shorthand without a built-in preset."
                )
            parsed.append(
                TargetConfig(
                    name=target_name,
                    path=preset.path,
                    enabled=value,
                    frontmatter=preset.frontmatter,
                )
            )
            continue
        if isinstance(value, str):
            parsed.append(
                TargetConfig(
                    name=target_name,
                    path=value.strip(),
                    enabled=True,
                    frontmatter=preset.frontmatter if preset else None,
                )
            )
            continue
        if not isinstance(value, dict):
            raise ConfigError(f"Target '{target_name}' must be a mapping, string, or boolean.")
        path = value.get("path", preset.path if preset else None)
        if not isinstance(path, str) or not path.strip():
            raise ConfigError(f"Target '{target_name}' requires a non-empty string 'path'.")
        enabled = _as_bool(value.get("enabled"), True, f"targets.{target_name}.enabled")
        extra_file = value.get("extra_file")
        if extra_file is not None and not isinstance(extra_file, str):
            raise ConfigError(f"targets.{target_name}.extra_file must be a string.")
        header = value.get("header")
        if header is not None and not isinstance(header, str):
            raise ConfigError(f"targets.{target_name}.header must be a string.")
        frontmatter = value.get("frontmatter", preset.frontmatter if preset else None)
        if frontmatter is not None and not isinstance(frontmatter, str):
            raise ConfigError(f"targets.{target_name}.frontmatter must be a string.")
        extra_clean = (
            extra_file.strip() if isinstance(extra_file, str) and extra_file.strip() else None
        )
        fm_clean = (
            frontmatter.strip()
            if isinstance(frontmatter, str) and frontmatter.strip()
            else None
        )
        parsed.append(
            TargetConfig(
                name=target_name,
                path=path.strip(),
                enabled=enabled,
                extra_file=extra_clean,
                header=header,
                frontmatter=fm_clean,
            )
        )
    return parsed


def _parse_audit(raw_audit: Any) -> AuditConfig:
    if raw_audit is None:
        return AuditConfig()
    if not isinstance(raw_audit, dict):
        raise ConfigError("'audit' must be a mapping.")
    return AuditConfig(
        scan_git_history=_as_bool(
            raw_audit.get("scan_git_history"), True, "audit.scan_git_history"
        ),
        check_gitignore=_as_bool(
            raw_audit.get("check_gitignore"), True, "audit.check_gitignore"
        ),
        block_sync_on=parse_severity_or_none(
            raw_audit.get("block_sync_on", "high"), "audit.block_sync_on"
        ),
        sensitive_terms=_as_str_list(raw_audit.get("sensitive_terms"), "audit.sensitive_terms"),
        allowed_emails=_as_str_list(raw_audit.get("allowed_emails"), "audit.allowed_emails"),
        allowed_paths=_as_str_list(raw_audit.get("allowed_paths"), "audit.allowed_paths"),
        ignore_paths=_as_str_list(raw_audit.get("ignore_paths"), "audit.ignore_paths"),
        extra_gitignore_patterns=_as_str_list(
            raw_audit.get("extra_gitignore_patterns"), "audit.extra_gitignore_patterns"
        ),
    )


def load_config(
    root: Path,
    explicit_path: Path | None = None,
    *,
    required: bool = True,
) -> AppConfig:
    """Load ``agentsync.yaml`` from ``root`` or return defaults when optional."""
    config_path = find_config_path(root, explicit_path)
    if config_path is None:
        if required:
            raise ConfigError(
                f"No {DEFAULT_CONFIG_NAME} found in {root}. Run `agentsync-guard init` first."
            )
        return AppConfig(targets=default_targets(), audit=AuditConfig(), config_path=None)

    try:
        raw_text = config_path.read_text(encoding="utf-8-sig")
        data = yaml.safe_load(raw_text)
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"Failed to read {config_path}: {exc}") from exc

    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ConfigError(f"{config_path} must contain a YAML mapping at the top level.")

    version = data.get("version", 1)
    if not isinstance(version, int) or isinstance(version, bool) or version != 1:
        raise ConfigError(f"Unsupported config version '{version}'. Expected 1.")

    source = data.get("source", ".agents/rules.md")
    if not isinstance(source, str) or not source.strip():
        raise ConfigError("'source' must be a non-empty string path.")

    targets = _parse_targets(data.get("targets"))
    audit = _parse_audit(data.get("audit"))

    return AppConfig(
        version=version,
        source=source.strip(),
        targets=targets,
        audit=audit,
        config_path=config_path,
    )
