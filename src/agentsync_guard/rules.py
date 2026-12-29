"""Rule rendering, frontmatter handling, drift detection, diffing, and syncing."""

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

_FRONTMATTER_RE = re.compile(r"^---\n.*?\n---\n+", re.DOTALL)
_MANAGED_HEADER_RE = re.compile(
    r"^(?:<!--\s*agentsync-guard:managed\b(?P<html_attrs>[^>]*)-->"
    r"|#\s*agentsync-guard:managed\b(?P<hash_attrs>.*))\n?"
)
_SHA_ATTR_RE = re.compile(r'sha256="([0-9a-fA-F]{12,64})"')
_INCLUDE_RE = re.compile(r"^[ \t]*<!--\s*@include\s+([^>]+?)\s*-->[ \t]*$", re.MULTILINE)
_ONLY_BLOCK_RE = re.compile(
    r"<!--\s*@only\s+([^>]+?)\s*-->(.*?)<!--\s*@endonly\s*-->\n?",
    re.DOTALL,
)
_EXCLUDE_BLOCK_RE = re.compile(
    r"<!--\s*@exclude\s+([^>]+?)\s*-->(.*?)<!--\s*@endexclude\s*-->\n?",
    re.DOTALL,
)
_MAX_INCLUDE_DEPTH = 5


def _expand_includes(
    root: Path,
    text: str,
    *,
    seen: set[Path],
    depth: int = 0,
) -> str:
    """Expand ``<!-- @include path/to/file.md -->`` safely inside ``root``."""
    if depth > _MAX_INCLUDE_DEPTH:
        raise ConfigError(f"@include nesting exceeded maximum depth ({_MAX_INCLUDE_DEPTH}).")

    def _replace(match: re.Match[str]) -> str:
        rel_ref = match.group(1).strip().strip('"').strip("'")
        inc_path = resolve_safe_relative_path(root, rel_ref, "@include")
        if inc_path in seen:
            raise ConfigError(f"Circular @include detected: {rel_ref}")
        if not inc_path.is_file():
            raise ConfigError(f"@include file not found: {rel_ref}")
        inc_text = normalize_newlines(inc_path.read_text(encoding="utf-8-sig")).strip()
        next_seen = seen | {inc_path}
        return _expand_includes(root, inc_text, seen=next_seen, depth=depth + 1)

    return _INCLUDE_RE.sub(_replace, text)


def _apply_conditional_blocks(text: str, target_name: str) -> str:
    """Filter ``@only`` and ``@exclude`` target-specific rule blocks."""
    target_key = target_name.strip().lower()

    def _parse_targets(raw: str) -> set[str]:
        return {item.strip().lower() for item in raw.split(",") if item.strip()}

    def _only_sub(match: re.Match[str]) -> str:
        allowed = _parse_targets(match.group(1))
        if target_key in allowed:
            return match.group(2).strip("\n") + "\n"
        return ""

    def _exclude_sub(match: re.Match[str]) -> str:
        excluded = _parse_targets(match.group(1))
        if target_key in excluded:
            return ""
        return match.group(2).strip("\n") + "\n"

    filtered = _ONLY_BLOCK_RE.sub(_only_sub, text)
    filtered = _EXCLUDE_BLOCK_RE.sub(_exclude_sub, filtered)
    # Collapse excessive blank lines left by removed blocks.
    return re.sub(r"\n{3,}", "\n\n", filtered).strip()


def normalize_newlines(text: str) -> str:
    """Normalize CRLF/CR line endings to LF for deterministic hashing and diffs."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def compute_content_hash(body: str) -> str:
    """Return a short SHA-256 hex digest of normalized body text."""
    normalized = normalize_newlines(body).rstrip("\n") + "\n"
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:12]


def _split_frontmatter(normalized_text: str) -> tuple[str, str]:
    """Split optional leading YAML frontmatter from body text."""
    match = _FRONTMATTER_RE.match(normalized_text)
    if not match:
        return "", normalized_text
    return match.group(0), normalized_text[match.end() :]


def _extract_managed_header(content: str) -> tuple[str | None, str] | None:
    """Return ``(recorded_sha256, body_without_header)`` if managed, else ``None``."""
    normalized = normalize_newlines(content)
    _, after_fm = _split_frontmatter(normalized)
    match = _MANAGED_HEADER_RE.match(after_fm)
    if not match:
        return None
    attrs = match.group("html_attrs") or match.group("hash_attrs") or ""
    sha_match = _SHA_ATTR_RE.search(attrs)
    recorded_sha = sha_match.group(1).lower() if sha_match else None
    rest = after_fm[match.end() :]
    if rest.startswith("\n"):
        rest = rest[1:]
    return recorded_sha, rest


def strip_managed_and_frontmatter(content: str) -> str:
    """Strip leading YAML frontmatter and managed markers when importing an existing file."""
    normalized = normalize_newlines(content)
    _, after_fm = _split_frontmatter(normalized)
    match = _MANAGED_HEADER_RE.match(after_fm)
    if match:
        after_fm = after_fm[match.end() :]
    return after_fm.lstrip("\n").rstrip() + "\n"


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

    source_path = resolve_safe_relative_path(root, source_rel, "source")
    expanded = _expand_includes(
        root,
        normalize_newlines(source_body),
        seen={source_path},
    )
    cleaned_source = _apply_conditional_blocks(expanded, target.name)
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

    fm_prefix = ""
    if target.frontmatter:
        fm_body = normalize_newlines(target.frontmatter).strip()
        fm_prefix = f"---\n{fm_body}\n---\n\n"
    return f"{fm_prefix}{header}\n{body}"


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


def _select_targets(config: AppConfig, only_targets: list[str] | None) -> set[str] | None:
    if not only_targets:
        return None
    selected = {item.strip().lower() for item in only_targets}
    known = {item.name.lower() for item in config.targets}
    unknown = sorted(selected - known)
    if unknown:
        raise ConfigError(
            f"Unknown target(s): {', '.join(unknown)}. "
            f"Configured targets: {', '.join(item.name for item in config.targets)}"
        )
    return selected


def _load_source_body(root: Path, config: AppConfig) -> str:
    source_path = resolve_safe_relative_path(root, config.source, "source")
    if not source_path.is_file():
        raise ConfigError(
            f"Source rules file not found: {source_path}. Run `agentsync-guard init` first."
        )
    return source_path.read_text(encoding="utf-8-sig")


def _classify_target_state(existing_norm: str, rendered: str) -> str:
    """Return one of: ``in-sync``, ``outdated``, ``unmanaged``, ``modified``."""
    if existing_norm == rendered:
        return "in-sync"
    managed = _extract_managed_header(existing_norm)
    if managed is None:
        return "unmanaged"
    recorded_sha, existing_body = managed
    actual_sha = compute_content_hash(existing_body)
    if recorded_sha is not None and actual_sha != recorded_sha:
        return "modified"
    return "outdated"


def inspect_status(
    root: Path,
    config: AppConfig,
    *,
    only_targets: list[str] | None = None,
) -> list[SyncResult]:
    """Read-only status check for every configured rule target."""
    source_body = _load_source_body(root, config)
    selected = _select_targets(config, only_targets)
    results: list[SyncResult] = []

    for target in config.targets:
        display_path = target.path.replace("\\", "/")
        if selected is not None and target.name.lower() not in selected:
            continue
        if not target.enabled and selected is None:
            results.append(
                SyncResult(
                    name=target.name,
                    path=display_path,
                    status="skipped",
                    message="Disabled in configuration.",
                )
            )
            continue

        target_path = resolve_safe_relative_path(root, target.path, f"targets.{target.name}.path")
        rendered = render_target_content(root, config.source, source_body, target)
        if not target_path.exists():
            results.append(
                SyncResult(
                    name=target.name,
                    path=display_path,
                    status="missing",
                    message="Target file does not exist yet. Run `agentsync-guard sync`.",
                )
            )
            continue

        existing_norm = normalize_newlines(target_path.read_text(encoding="utf-8-sig"))
        state = _classify_target_state(existing_norm, rendered)
        messages = {
            "in-sync": "Up to date with source rules.",
            "outdated": "Source rules changed. Run `agentsync-guard sync`.",
            "unmanaged": "Existing file is not managed by agentsync-guard.",
            "modified": "Managed file was edited outside agentsync-guard.",
        }
        diff = (
            ""
            if state == "in-sync"
            else make_unified_diff(existing_norm, rendered, display_path)
        )
        results.append(
            SyncResult(
                name=target.name,
                path=display_path,
                status=state,
                diff=diff,
                message=messages[state],
            )
        )
    return results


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
    source_body = _load_source_body(root, config)
    selected = _select_targets(config, only_targets)

    results: list[SyncResult] = []
    for target in config.targets:
        display_path = target.path.replace("\\", "/")
        if selected is not None and target.name.lower() not in selected:
            continue
        if not target.enabled and selected is None:
            results.append(
                SyncResult(
                    name=target.name,
                    path=display_path,
                    status="skipped",
                    message="Disabled in configuration.",
                )
            )
            continue

        target_path = resolve_safe_relative_path(root, target.path, f"targets.{target.name}.path")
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

        existing_norm = normalize_newlines(target_path.read_text(encoding="utf-8-sig"))
        state = _classify_target_state(existing_norm, rendered)

        if state == "in-sync":
            results.append(
                SyncResult(
                    name=target.name,
                    path=display_path,
                    status="unchanged",
                    message="Already up to date.",
                )
            )
            continue

        diff = make_unified_diff(existing_norm, rendered, display_path)

        if not force and state in ("unmanaged", "modified"):
            conflict_msg = (
                "Existing file is not managed by agentsync-guard. "
                "Review diff and pass --force to overwrite."
                if state == "unmanaged"
                else "Managed file was modified outside agentsync-guard. "
                "Move edits into the source file or pass --force to overwrite."
            )
            results.append(
                SyncResult(
                    name=target.name,
                    path=display_path,
                    status="conflict",
                    diff=diff,
                    message=conflict_msg,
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


def pull_rules_from_target(
    root: Path,
    config: AppConfig,
    target_ref: str,
    *,
    dry_run: bool = False,
) -> SyncResult:
    """Pull edits from a target rule file back into ``config.source``."""
    target_lower = target_ref.strip().lower()
    matched_target = next(
        (item for item in config.targets if item.name.lower() == target_lower),
        None,
    )
    if matched_target is not None:
        source_file = resolve_safe_relative_path(
            root, matched_target.path, f"targets.{matched_target.name}.path"
        )
        label = matched_target.name
    else:
        source_file = resolve_safe_relative_path(root, target_ref, "pull source")
        label = target_ref.replace("\\", "/")

    if not source_file.is_file():
        raise ConfigError(f"Pull source file not found: {source_file}")

    dest_path = resolve_safe_relative_path(root, config.source, "source")
    raw_input = source_file.read_text(encoding="utf-8-sig")
    cleaned_body = strip_managed_and_frontmatter(raw_input)
    if not cleaned_body.strip():
        raise ConfigError(f"Pull source file has no rule content: {source_file}")

    existing_body = (
        normalize_newlines(dest_path.read_text(encoding="utf-8-sig"))
        if dest_path.is_file()
        else ""
    )
    display_dest = config.source.replace("\\", "/")

    if existing_body == cleaned_body:
        return SyncResult(
            name=label,
            path=display_dest,
            status="unchanged",
            message=f"{display_dest} already matches {source_file.name}.",
        )

    diff = make_unified_diff(existing_body, cleaned_body, display_dest)
    if dry_run:
        return SyncResult(
            name=label,
            path=display_dest,
            status="dry-run",
            diff=diff,
            message=f"Would pull rules from {source_file.name} into {display_dest}.",
        )

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    with dest_path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(cleaned_body)
    return SyncResult(
        name=label,
        path=display_dest,
        status="pulled",
        diff=diff,
        message=f"Pulled rules from {source_file.name} into {display_dest}.",
    )
