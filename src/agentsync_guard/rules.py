"""Rule rendering, managed-file conflict detection, diffing, and syncing."""

from __future__ import annotations

import difflib
import hashlib
import re
from pathlib import Path

from agentsync_guard.config import (
    AppConfig,
    ConfigError,
    TargetConfig,
    resolve_safe_relative_path,
)
from agentsync_guard.models import SyncResult

_MANAGED_HEADER_RE = re.compile(
    r"^(?:<!--\s*agentsync-guard:managed\b(?P<html_attrs>[^>]*)-->|#\s*agentsync-guard:managed\b(?P<hash_attrs>.*))\n?"
)
_SHA_ATTR_RE = re.compile(r'sha256="([0-9a-fA-F]{12,64})"')


def normalize_newlines(text: str) -> str:
    """Normalize CRLF/CR line endings to LF for deterministic hashing and diffs."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def compute_content_hash(body: str) -> str:
    """Return a short SHA-256 hex digest of normalized body text."""
    normalized = normalize_newlines(body).rstrip("\n") + "\n"
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:12]


def _extract_managed_header(content: str) -> tuple[str | None, str] | None:
    """Return ``(recorded_sha256, body_without_header)`` if managed, else ``None``."""
    normalized = normalize_newlines(content)
    match = _MANAGED_HEADER_RE.match(normalized)
    if not match:
        return None
    attrs = match.group("html_attrs") or match.group("hash_attrs") or ""
    sha_match = _SHA_ATTR_RE.search(attrs)
    recorded_sha = sha_match.group(1).lower() if sha_match else None
    rest = normalized[match.end() :]
    if rest.startswith("\n"):
        rest = rest[1:]
    return recorded_sha, rest


def build_managed_header(source_rel: str, target_name: str, body_hash: str) -> str:
    """Construct a managed header comment marking generated rule files."""
    normalized_source = source_rel.replace("\\", "/")
    return (
        f'<!-- agentsync-guard:managed source="{normalized_source}" '
        f'target="{target_name}" sha256="{body_hash}" -->\n'
    )


def render_target_content(
    root: Path,
    source_rel: str,
    source_body: str,
    target: TargetConfig,
) -> str:
    """Render final UTF-8 LF content for a single AI tool rule file."""
    sections: list[str] = []
    if target.header:
        sections.append(normalize_newlines(target.header).strip())

    cleaned_source = normalize_newlines(source_body).strip()
    if cleaned_source:
        sections.append(cleaned_source)

    if target.extra_file:
        extra_path = resolve_safe_relative_path(
            root, target.extra_file, f"targets.{target.name}.extra_file"
        )
        if not extra_path.is_file():
            raise ConfigError(
                f"Extra rule file for target '{target.name}' not found: {target.extra_file}"
            )
        extra_text = normalize_newlines(extra_path.read_text(encoding="utf-8-sig")).strip()
        if extra_text:
            sections.append(extra_text)

    body = "\n\n---\n\n".join(sections) + "\n"
    body_hash = compute_content_hash(body)
    header = build_managed_header(source_rel, target.name, body_hash)
    return f"{header}\n{body}"


def make_unified_diff(old_text: str, new_text: str, display_path: str) -> str:
    """Generate a clean unified diff with LF endings."""
    old_lines = normalize_newlines(old_text).splitlines(keepends=True)
    new_lines = normalize_newlines(new_text).splitlines(keepends=True)
    normalized_path = display_path.replace("\\", "/")
    diff = difflib.unified_diff(
        old_lines,
        new_lines,
        fromfile=f"a/{normalized_path}",
        tofile=f"b/{normalized_path}",
    )
    return "".join(diff)


def sync_rules(
    root: Path,
    config: AppConfig,
    *,
    dry_run: bool = False,
    force: bool = False,
    only_targets: list[str] | None = None,
) -> list[SyncResult]:
    """Render and optionally write all enabled target rule files.

    Detects unmanaged existing files and manual edits to managed files unless
    ``force=True``.
    """
    source_path = resolve_safe_relative_path(root, config.source, "source")
    if not source_path.is_file():
        raise ConfigError(
            f"Source rules file not found: {source_path}. Run `agentsync-guard init` first."
        )

    source_body = source_path.read_text(encoding="utf-8-sig")
    selected = {item.strip().lower() for item in only_targets} if only_targets else None
    if selected is not None:
        known = {item.name.lower() for item in config.targets}
        unknown = sorted(selected - known)
        if unknown:
            raise ConfigError(
                f"Unknown target(s): {', '.join(unknown)}. "
                f"Configured targets: {', '.join(item.name for item in config.targets)}"
            )

    results: list[SyncResult] = []
    for target in config.targets:
        if selected is not None and target.name.lower() not in selected:
            continue
        if not target.enabled and selected is None:
            results.append(
                SyncResult(
                    name=target.name,
                    path=target.path.replace("\\", "/"),
                    status="skipped",
                    message="Disabled in configuration.",
                )
            )
            continue

        target_path = resolve_safe_relative_path(root, target.path, f"targets.{target.name}.path")
        display_path = target.path.replace("\\", "/")
        rendered = render_target_content(root, config.source, source_body, target)

        if not target_path.exists():
            diff = make_unified_diff("", rendered, display_path)
            if dry_run:
                results.append(
                    SyncResult(
                        name=target.name,
                        path=display_path,
                        status="dry-run",
                        diff=diff,
                        message="Would create file.",
                    )
                )
            else:
                target_path.parent.mkdir(parents=True, exist_ok=True)
                with target_path.open("w", encoding="utf-8", newline="\n") as fh:
                    fh.write(rendered)
                results.append(
                    SyncResult(
                        name=target.name,
                        path=display_path,
                        status="created",
                        diff=diff,
                        message="Created rule file.",
                    )
                )
            continue

        existing_raw = target_path.read_text(encoding="utf-8-sig")
        existing_norm = normalize_newlines(existing_raw)

        if existing_norm == rendered:
            results.append(
                SyncResult(
                    name=target.name,
                    path=display_path,
                    status="unchanged",
                    message="Already up to date.",
                )
            )
            continue

        managed = _extract_managed_header(existing_norm)
        diff = make_unified_diff(existing_norm, rendered, display_path)

        if not force:
            if managed is None:
                results.append(
                    SyncResult(
                        name=target.name,
                        path=display_path,
                        status="conflict",
                        diff=diff,
                        message=(
                            "Existing file is not managed by agentsync-guard. "
                            "Review diff and pass --force to overwrite."
                        ),
                    )
                )
                continue
            recorded_sha, existing_body = managed
            actual_sha = compute_content_hash(existing_body)
            if recorded_sha is not None and actual_sha != recorded_sha:
                results.append(
                    SyncResult(
                        name=target.name,
                        path=display_path,
                        status="conflict",
                        diff=diff,
                        message=(
                            "Managed file was modified outside agentsync-guard. "
                            "Move edits into the source file or pass --force to overwrite."
                        ),
                    )
                )
                continue

        if dry_run:
            results.append(
                SyncResult(
                    name=target.name,
                    path=display_path,
                    status="dry-run",
                    diff=diff,
                    message="Would update file.",
                )
            )
        else:
            target_path.parent.mkdir(parents=True, exist_ok=True)
            with target_path.open("w", encoding="utf-8", newline="\n") as fh:
                fh.write(rendered)
            results.append(
                SyncResult(
                    name=target.name,
                    path=display_path,
                    status="updated",
                    diff=diff,
                    message="Updated rule file.",
                )
            )

    return results
