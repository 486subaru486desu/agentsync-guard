"""Rule rendering, frontmatter handling, drift detection, diffing, and syncing."""

from __future__ import annotations

import difflib
import hashlib
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import NamedTemporaryFile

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

RuleCheck = Callable[[dict[Path, str]], None]


def _read_rule(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        raise ConfigError(f"Cannot read UTF-8 rules from {path.name}.") from exc


def _include_ref(match: re.Match[str]) -> str:
    return match.group(1).strip().strip('"').strip("'")


def discover_includes(root: Path, config: AppConfig) -> set[Path]:
    """Find reachable inputs for audit/watch, even while a sibling is missing."""
    try:
        source = resolve_safe_relative_path(root, config.source, "source")
    except ConfigError:
        return set()
    visited = {source}
    level = {source}
    for _ in range(_MAX_INCLUDE_DEPTH):
        children = set()
        for path in level:
            try:
                text = _read_rule(path)
            except ConfigError:
                continue
            for match in _INCLUDE_RE.finditer(text):
                try:
                    child = resolve_safe_relative_path(root, _include_ref(match), "@include")
                except ConfigError:
                    continue
                if child not in visited and child.is_file():
                    children.add(child)
        if not children:
            break
        visited.update(children)
        level = children
    return visited - {source}


def _expand_includes(
    root: Path,
    text: str,
    *,
    seen: set[Path],
    inputs: dict[Path, str] | None = None,
    depth: int = 0,
) -> str:
    """Expand ``<!-- @include path/to/file.md -->`` safely inside ``root``."""
    if depth > _MAX_INCLUDE_DEPTH:
        raise ConfigError(f"@include nesting exceeded maximum depth ({_MAX_INCLUDE_DEPTH}).")

    if inputs is None:
        inputs = {}

    def _replace(match: re.Match[str]) -> str:
        rel_ref = _include_ref(match)
        inc_path = resolve_safe_relative_path(root, rel_ref, "@include")
        if inc_path in seen:
            raise ConfigError(f"Circular @include detected: {rel_ref}")
        if not inc_path.is_file():
            raise ConfigError(f"@include file not found: {rel_ref}")
        if inc_path not in inputs:
            inputs[inc_path] = _read_rule(inc_path).strip()
        next_seen = seen | {inc_path}
        return _expand_includes(
            root, inputs[inc_path], seen=next_seen, inputs=inputs, depth=depth + 1
        )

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
    source_path = resolve_safe_relative_path(root, source_rel, "source")
    expanded = _expand_includes(root, normalize_newlines(source_body), seen={source_path})
    return _render_expanded(root, source_rel, expanded, target)


def _render_expanded(root: Path, source_rel: str, expanded: str, target: TargetConfig) -> str:
    sections: list[str] = []
    if target.header:
        sections.append(normalize_newlines(target.header).strip())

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
        extra_text = _read_rule(extra_path).strip()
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
    # Keep deletion and insertion on separate lines in the interactive preview,
    # including when an editor left the last line unterminated.
    return "".join(
        line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
        for line in diff
    )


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
    return _read_rule(source_path)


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
        # After a pull the body may already be correct. Only refresh the marker
        # when replacing its checksum makes the entire file match byte for byte.
        refreshed = existing_norm.replace(f'sha256="{recorded_sha}"', f'sha256="{actual_sha}"', 1)
        if refreshed == rendered:
            return "outdated"
        return "modified"
    return "outdated"


@dataclass(frozen=True)
class _TargetPlan:
    result: SyncResult
    path: Path | None = None
    existing: str | None = None
    rendered: str = ""


def _plan_targets(
    root: Path,
    config: AppConfig,
    only_targets: list[str] | None,
    *,
    include_diff: bool,
    source_body: str | None = None,
) -> list[_TargetPlan]:
    """Read and validate the whole selection before writing any file."""
    selected = _select_targets(config, only_targets)
    source = resolve_safe_relative_path(root, config.source, "source")
    includes: dict[Path, str] = {}
    body = _load_source_body(root, config) if source_body is None else source_body
    expanded = _expand_includes(root, body, seen={source}, inputs=includes)
    protected = {source, *includes}
    if config.config_path:
        protected.add(config.config_path.resolve())
    for target in config.targets:
        if target.extra_file:
            protected.add(resolve_safe_relative_path(root, target.extra_file, "extra_file"))

    outputs: dict[Path, str] = {}
    plans = []
    for target in config.targets:
        display = target.path.replace("\\", "/")
        if selected is not None and target.name.lower() not in selected:
            continue
        if not target.enabled and selected is None:
            skipped = SyncResult(
                target.name, display, "skipped", message="Disabled in configuration."
            )
            plans.append(_TargetPlan(skipped))
            continue

        path = resolve_safe_relative_path(root, target.path, f"targets.{target.name}.path")
        if path in protected:
            raise ConfigError(f"Target '{target.name}' would overwrite a rule input: {display}")
        if path in outputs:
            raise ConfigError(f"Targets '{outputs[path]}' and '{target.name}' share {display}.")
        if path.exists() and not path.is_file():
            raise ConfigError(f"Target is not a file: {display}")
        if any(parent in outputs or parent.is_file() for parent in path.parents) or any(
            path in other.parents for other in outputs
        ):
            raise ConfigError(f"File and directory paths overlap for target: {display}")
        outputs[path] = target.name
        rendered = _render_expanded(root, config.source, expanded, target)
        existing = _read_rule(path) if path.exists() else None
        state = "missing" if existing is None else _classify_target_state(existing, rendered)
        messages = {
            "missing": "Target file does not exist yet. Run agentsync-guard sync.",
            "in-sync": "Up to date with source rules.",
            "outdated": "Run agentsync-guard sync to refresh this file.",
            "unmanaged": "Existing file is not managed by agentsync-guard.",
            "modified": "Managed file was edited outside agentsync-guard.",
        }
        diff = ""
        if include_diff and state != "in-sync":
            diff = make_unified_diff(existing or "", rendered, display)
        result = SyncResult(target.name, display, state, diff, messages[state])
        plans.append(_TargetPlan(result, path, existing, rendered))
    return plans


def inspect_status(
    root: Path,
    config: AppConfig,
    *,
    only_targets: list[str] | None = None,
    include_diff: bool = True,
) -> list[SyncResult]:
    """Read-only status check for every configured rule target."""
    plans = _plan_targets(root, config, only_targets, include_diff=include_diff)
    return [plan.result for plan in plans]


def _write_rule(path: Path, rendered: str) -> None:
    """Replace one file only after its complete UTF-8 content is on disk."""
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=path.parent, delete=False
        ) as stream:
            temporary = Path(stream.name)
            stream.write(rendered)
        if path.exists():
            shutil.copymode(path, temporary)
        temporary.replace(path)
    except OSError as exc:
        raise ConfigError(f"Could not write rule file: {path.name}") from exc
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def sync_rules(
    root: Path,
    config: AppConfig,
    *,
    dry_run: bool = False,
    force: bool = False,
    only_targets: list[str] | None = None,
    abort_on_conflict: bool = False,
    include_diff: bool = True,
    check: RuleCheck | None = None,
) -> list[SyncResult]:
    """Preflight the selected files, then apply the same reviewed text."""
    if abort_on_conflict and force:
        raise ConfigError("Choose either --abort-on-conflict or --force.")
    plans = _plan_targets(root, config, only_targets, include_diff=include_diff)
    return _apply_plans(
        plans, dry_run=dry_run, force=force, abort_on_conflict=abort_on_conflict, check=check
    )


def _apply_plans(
    plans: list[_TargetPlan],
    *,
    dry_run: bool = False,
    force: bool = False,
    abort_on_conflict: bool = True,
    check: RuleCheck | None = None,
) -> list[SyncResult]:
    """Apply a reviewed batch, preserving the final concurrent edit check."""
    if check is not None:
        check({p.path: p.rendered for p in plans if p.path is not None})

    conflicts = set() if force else {"unmanaged", "modified"}
    abort = abort_on_conflict and any(p.result.status in conflicts for p in plans)
    results = []
    writes: dict[Path, _TargetPlan] = {}
    for plan in plans:
        item = plan.result
        if plan.path is None:
            results.append(item)
            continue
        if item.status == "in-sync":
            status, message = "unchanged", "Already up to date."
        elif item.status in conflicts:
            status, message = "conflict", item.message
        elif abort:
            status, message = "skipped", "Another selected target has a conflict."
        elif dry_run:
            status = "dry-run"
            message = "Would create file." if plan.existing is None else "Would update file."
        else:
            if plan.existing is None:
                status, message = "created", "Created rule file."
            else:
                status, message = "updated", "Updated rule file."
            writes[plan.path] = plan
        results.append(replace(item, status=status, message=message))

    # A history audit can take time. Check again before applying the batch.
    for path, plan in writes.items():
        current = _read_rule(path) if path.exists() else None
        if current != plan.existing:
            raise ConfigError(f"Target changed during sync: {plan.result.path}. Retry sync.")
    for path, plan in writes.items():
        _write_rule(path, plan.rendered)
    return results


def pull_rules_from_target(
    root: Path,
    config: AppConfig,
    target_ref: str,
    *,
    dry_run: bool = False,
    force: bool = False,
    check: RuleCheck | None = None,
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
        for candidate in config.targets:
            if resolve_safe_relative_path(root, candidate.path, "target") == source_file:
                matched_target = candidate
                break

    if not source_file.is_file():
        raise ConfigError(f"Pull source file not found: {source_file}")

    dest_path = resolve_safe_relative_path(root, config.source, "source")
    if source_file == dest_path:
        raise ConfigError("Cannot pull the source rules file into itself.")
    if config.config_path and dest_path == config.config_path.resolve():
        raise ConfigError("The source rules file would overwrite the configuration.")
    raw_input = _read_rule(source_file)
    cleaned_body = strip_managed_and_frontmatter(raw_input)
    if not cleaned_body.strip():
        raise ConfigError(f"Pull source file has no rule content: {source_file}")

    original = _read_rule(dest_path) if dest_path.exists() else None
    existing_body = original or ""
    display_dest = config.source.replace("\\", "/")
    if check is not None:
        check({dest_path: cleaned_body})

    if existing_body == cleaned_body:
        return SyncResult(
            name=label,
            path=display_dest,
            status="unchanged",
            message=f"{display_dest} already matches {source_file.name}.",
        )

    diff = make_unified_diff(existing_body, cleaned_body, display_dest)
    if not force:
        reason = ""
        managed = _extract_managed_header(raw_input)
        conditional = re.search(r"<!--\s*@(only|exclude)\b", existing_body)
        if _INCLUDE_RE.search(existing_body) or conditional:
            reason = "Pull would flatten shared includes or conditional blocks."
        elif matched_target and (matched_target.header or matched_target.extra_file):
            reason = "Pull would copy target-specific sections into the shared rules."
        elif managed and original is not None:
            recorded, _ = managed
            shared = _apply_conditional_blocks(existing_body, label)
            if recorded != compute_content_hash(shared):
                reason = "Source rules differ from the last sync."
        if reason:
            return SyncResult(
                name=label, path=display_dest, status="conflict", diff=diff, message=reason
            )
    if dry_run:
        return SyncResult(
            name=label,
            path=display_dest,
            status="dry-run",
            diff=diff,
            message=f"Would pull rules from {source_file.name} into {display_dest}.",
        )

    if (_read_rule(dest_path) if dest_path.exists() else None) != original:
        raise ConfigError("Source rules changed during pull. Retry pull.")
    _write_rule(dest_path, cleaned_body)
    return SyncResult(
        name=label,
        path=display_dest,
        status="pulled",
        diff=diff,
        message=f"Pulled rules from {source_file.name} into {display_dest}.",
    )
