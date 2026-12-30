"""Privacy and repository public-readiness auditor."""

from __future__ import annotations

import fnmatch
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from agentsync_guard.baseline import apply_baseline
from agentsync_guard.config import AppConfig, ConfigError, resolve_safe_relative_path
from agentsync_guard.git_utils import (
    get_commit_metadata,
    git_available,
    is_git_repo,
    iter_added_lines,
    iter_staged_added_lines,
    list_staged_files,
    list_tracked_files,
)
from agentsync_guard.models import AuditReport, Finding, Severity
from agentsync_guard.rules import discover_includes

MAX_FILE_BYTES = 1_000_000

_SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    "dist",
    "build",
}

_COMMON_AI_RULE_FILES = (
    "AGENTS.md",
    "GEMINI.md",
    "CLAUDE.md",
    "OPENCODE.md",
    "opencode.json",
    ".cursorrules",
    ".clinerules",
    ".github/copilot-instructions.md",
    ".windsurfrules",
)

_INLINE_IGNORE_MARKER = "agentsync-guard:ignore"
_GUARDIGNORE_FILENAME = ".agentsync-guardignore"

_DEFAULT_GITIGNORE_CHECKS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (".env", (".env", ".env.*", "*.env")),
    ("*.key", ("*.key",)),
    ("*.pem", ("*.pem",)),
    ("credentials.json", ("credentials.json", "*credentials*.json")),
    ("token.json", ("token.json", "*token*.json")),
    ("auth.json", ("auth.json", "*auth*.json")),
    (".codex/", (".codex", ".codex/")),
)

_TRACKED_SENSITIVE_NAMES = {
    ".env",
    "credentials.json",
    "token.json",
    "auth.json",
    "id_rsa",
    "id_ed25519",
    "id_ecdsa",
    "id_dsa",
}

_SAFE_ENV_SUFFIXES = (".example", ".sample", ".template", ".dist")

_SAFE_PATH_USERS = {
    "user",
    "username",
    "yourname",
    "your-name",
    "your_name",
    "your-user",
    "your_user",
    "example",
    "alice",
    "bob",
    "name",
    "xxx",
    "runner",
    "runneradmin",
    "codespace",
    "default",
    "public",
    "shared",
}

_PLACEHOLDER_MARKERS = (
    "your_",
    "your-",
    "example",
    "placeholder",
    "changeme",
    "change-me",
    "dummy",
    "sample",
    "xxxx",
    "****",
    "<",
    ">",
    "${",
    "os.environ",
    "os.getenv",
    "process.env",
    "env.",
    "getenv(",
)


@dataclass(frozen=True)
class _SecretRule:
    name: str
    pattern: re.Pattern[str]
    group: int = 0
    is_generic: bool = False


_SECRET_RULES: tuple[_SecretRule, ...] = (
    _SecretRule(
        name="openai-api-key",
        pattern=re.compile(r"\bsk-(?:proj-|svcacct-|admin-)?[A-Za-z0-9_-]{20,}\b"),
    ),
    _SecretRule(
        name="anthropic-api-key",
        pattern=re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}\b"),
    ),
    _SecretRule(
        name="github-token",
        pattern=re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b"),
    ),
    _SecretRule(
        name="google-api-key",
        pattern=re.compile(r"\bAIza[0-9A-Za-z\-_]{30,}\b"),
    ),
    _SecretRule(
        name="aws-access-key",
        pattern=re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    ),
    _SecretRule(
        name="slack-token",
        pattern=re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{10,}\b"),
    ),
    _SecretRule(
        name="huggingface-token",
        pattern=re.compile(r"\bhf_[A-Za-z0-9]{20,}\b"),
    ),
    _SecretRule(
        name="gitlab-token",
        pattern=re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}\b"),
    ),
    _SecretRule(
        name="pypi-token",
        pattern=re.compile(r"\bpypi-[A-Za-z0-9_-]{20,}\b"),
    ),
    _SecretRule(
        name="npm-token",
        pattern=re.compile(r"\bnpm_[A-Za-z0-9]{20,}\b"),
    ),
    _SecretRule(
        name="stripe-live-key",
        pattern=re.compile(r"\b(?:sk|rk)_live_[0-9A-Za-z]{20,}\b"),
    ),
    _SecretRule(
        name="sendgrid-api-key",
        pattern=re.compile(r"\bSG\.[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}\b"),
    ),
    _SecretRule(
        name="jwt-token",
        pattern=re.compile(
            r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"
        ),
    ),
    _SecretRule(
        name="db-connection-string",
        pattern=re.compile(
            r"""(?i)\b(?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis)"""
            r"""\://(?:[^:@/\s"'`]*):([^@/\s"'`]{4,})@[^/\s"'`]+"""
        ),
        group=1,
        is_generic=True,
    ),
    _SecretRule(
        name="private-key-header",
        pattern=re.compile(
            r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP |ENCRYPTED )?PRIVATE KEY-----"
        ),
    ),
    _SecretRule(
        name="generic-secret-assignment",
        pattern=re.compile(
            r"""(?i)\b(?:api[_-]?key|access[_-]?token|auth[_-]?token|secret[_-]?key|client[_-]?secret|password|passwd)\b\s*[:=]\s*["']?([^\s"'`,;]{12,})["']?"""
        ),
        group=1,
        is_generic=True,
    ),
)

_WINDOWS_USER_PATH_RE = re.compile(
    r"""(?<![A-Za-z0-9])[A-Za-z]:[\\/]+Users[\\/]+([^\\/\s"'`,;:)\]}<>]+)"""
)
_MACOS_USER_PATH_RE = re.compile(r"""(?<![A-Za-z0-9_./:-])/Users/([^/\s"'`,;:)\]}<>]+)""")
_LINUX_HOME_PATH_RE = re.compile(r"""(?<![A-Za-z0-9_./:-])/home/([^/\s"'`,;:)\]}<>]+)""")


def mask_value(value: str) -> str:
    """Mask a secret or sensitive term so reports never leak the full value."""
    text = value.strip()
    if len(text) <= 4:
        return "*" * len(text) if text else "***"
    if len(text) <= 10:
        return f"{text[0]}{'*' * (len(text) - 2)}{text[-1]}"
    return f"{text[:6]}...{text[-4:]}"


def _looks_like_placeholder(value: str) -> bool:
    lowered = value.strip().lower()
    if lowered in (
        "true",
        "false",
        "none",
        "null",
        "undefined",
        "redacted",
        "password",
        "passwd",
        "pass",
        "secret",
    ):
        return True
    if lowered.startswith("$"):
        return True
    if lowered.startswith("{") and lowered.endswith("}"):
        return True
    return any(marker in lowered for marker in _PLACEHOLDER_MARKERS)


def _is_safe_email(email: str, allowed_emails: list[str]) -> bool:
    lowered = email.strip().lower()
    if not lowered or "@" not in lowered:
        return True
    if "noreply" in lowered:
        return True
    domain = lowered.split("@", 1)[1]
    if domain in ("example.com", "example.org", "example.net", "localhost", "localdomain"):
        return True
    for allowed in allowed_emails:
        item = allowed.strip().lower()
        if not item:
            continue
        if item.startswith("@") and domain == item[1:]:
            return True
        if lowered == item:
            return True
    return False


def _is_safe_path(full_match: str, username: str, allowed_paths: list[str]) -> bool:
    user_lower = username.strip().lower()
    if not user_lower or user_lower in _SAFE_PATH_USERS:
        return True
    if set(user_lower) <= {".", "*", "-", "_"}:
        return True
    if any(ch in username for ch in ("<", ">", "{", "}", "$", "*", "(", ")", "[", "]", "^")):
        return True
    match_lower = full_match.lower()
    for allowed in allowed_paths:
        token = allowed.strip().lower()
        if token and token in match_lower:
            return True
    return False


def _matches_ignore(rel_path: str, ignore_patterns: list[str]) -> bool:
    normalized = rel_path.replace("\\", "/")
    for pattern in ignore_patterns:
        pat = pattern.replace("\\", "/").strip()
        if not pat:
            continue
        if fnmatch.fnmatch(normalized, pat) or fnmatch.fnmatch(Path(normalized).name, pat):
            return True
        if pat.endswith("/") and normalized.startswith(pat):
            return True
    return False


def _is_binary_file(path: Path) -> bool:
    try:
        with path.open("rb") as fh:
            chunk = fh.read(8192)
    except OSError:
        return True
    return b"\x00" in chunk


def _load_guardignore_patterns(root: Path) -> list[str]:
    ignore_file = root / _GUARDIGNORE_FILENAME
    if not ignore_file.is_file():
        return []
    patterns: list[str] = []
    for raw in ignore_file.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        patterns.append(line)
    return patterns


def _collect_files_to_scan(root: Path, config: AppConfig, scan_all: bool) -> list[str]:
    candidates: set[str] = set()
    root_resolved = root.resolve()
    ignore_patterns = [*config.audit.ignore_paths, *_load_guardignore_patterns(root_resolved)]

    if scan_all:
        if git_available() and is_git_repo(root):
            for tracked in list_tracked_files(root):
                if (root / tracked).is_file():
                    candidates.add(tracked)
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            rel = path.relative_to(root_resolved)
            if any(part in _SKIP_DIRS for part in rel.parts):
                continue
            candidates.add(rel.as_posix())
    else:
        for included in discover_includes(root_resolved, config):
            candidates.add(included.relative_to(root_resolved).as_posix())
        for rel_candidate in (config.source, *(t.path for t in config.targets)):
            try:
                resolved = resolve_safe_relative_path(root, rel_candidate, "scan path")
            except ConfigError:
                continue
            if resolved.is_file():
                candidates.add(resolved.relative_to(root_resolved).as_posix())
        for target in config.targets:
            if target.extra_file:
                try:
                    resolved = resolve_safe_relative_path(root, target.extra_file, "extra_file")
                except ConfigError:
                    continue
                if resolved.is_file():
                    candidates.add(resolved.relative_to(root_resolved).as_posix())
        for common in _COMMON_AI_RULE_FILES:
            candidate = root / common
            if candidate.is_file():
                candidates.add(common)
        for folder in (".agents", ".cursor/rules"):
            dir_path = root / folder
            if dir_path.is_dir():
                for item in dir_path.rglob("*"):
                    if item.is_file():
                        candidates.add(item.relative_to(root_resolved).as_posix())
        if config.config_path is not None and config.config_path.is_file():
            try:
                candidates.add(config.config_path.resolve().relative_to(root_resolved).as_posix())
            except ValueError:
                pass

    filtered: list[str] = []
    for rel_path in sorted(candidates):
        if _matches_ignore(rel_path, ignore_patterns):
            continue
        full_path = root / rel_path
        try:
            if full_path.stat().st_size > MAX_FILE_BYTES:
                continue
        except OSError:
            continue
        if _is_binary_file(full_path):
            continue
        filtered.append(rel_path)
    return filtered


def _has_inline_ignore(line_text: str) -> bool:
    """Return True when a line carries the explicit ``agentsync-guard:ignore`` comment."""
    return _INLINE_IGNORE_MARKER in line_text.lower()


def _scan_line(
    line_text: str,
    *,
    source: str,
    location: str,
    sensitive_terms: list[str],
    allowed_paths: list[str],
    skip_custom_terms: bool = False,
    commit: str | None = None,
    line_number: int | None = None,
) -> list[Finding]:
    if _has_inline_ignore(line_text):
        return []
    findings: list[Finding] = []

    for rule in _SECRET_RULES:
        for match in rule.pattern.finditer(line_text):
            secret_value = match.group(rule.group)
            if rule.is_generic and _looks_like_placeholder(secret_value):
                continue
            if rule.name == "private-key-header":
                excerpt = "-----BEGIN ... PRIVATE KEY-----"
            else:
                excerpt = mask_value(secret_value)
            findings.append(
                Finding(
                    category="secret",
                    severity=Severity.HIGH,
                    source=source,
                    location=location,
                    rule=rule.name,
                    excerpt=excerpt,
                    recommendation=(
                        "Remove the credential, rotate/revoke it immediately, and move it "
                        "to environment variables or a secret manager."
                    ),
                    commit=commit,
                    line=line_number,
                )
            )

    for rule_name, regex in (
        ("windows-local-path", _WINDOWS_USER_PATH_RE),
        ("macos-local-path", _MACOS_USER_PATH_RE),
        ("linux-home-path", _LINUX_HOME_PATH_RE),
    ):
        for match in regex.finditer(line_text):
            full_match = match.group(0)
            username = match.group(1)
            if _is_safe_path(full_match, username, allowed_paths):
                continue
            findings.append(
                Finding(
                    category="local-path",
                    severity=Severity.MEDIUM,
                    source=source,
                    location=location,
                    rule=rule_name,
                    excerpt=full_match,
                    recommendation=(
                        "Replace machine-specific paths with relative paths, environment "
                        "variables, or placeholders."
                    ),
                    commit=commit,
                    line=line_number,
                )
            )

    if not skip_custom_terms:
        lowered_line = line_text.lower()
        for idx, term in enumerate(sensitive_terms, start=1):
            needle = term.lower()
            if needle and needle in lowered_line:
                findings.append(
                    Finding(
                        category="custom-term",
                        severity=Severity.HIGH,
                        source=source,
                        location=location,
                        rule=f"sensitive-term-{idx}",
                        excerpt=mask_value(term),
                        recommendation=(
                            "Remove the custom sensitive term before publishing or syncing. "
                            "Keep private terms in a gitignored file or pass --sensitive."
                        ),
                        commit=commit,
                        line=line_number,
                    )
                )

    return findings


def _is_sensitive_filename(rel_path: str) -> bool:
    name = Path(rel_path).name.lower()
    if name in _TRACKED_SENSITIVE_NAMES:
        return True
    if name.startswith(".env.") and not name.endswith(_SAFE_ENV_SUFFIXES):
        return True
    return name.endswith((".pem", ".key"))


def _check_gitignore(
    root: Path,
    extra_patterns: list[str],
    tracked_files: list[str],
) -> list[Finding]:
    findings: list[Finding] = []
    gitignore_path = root / ".gitignore"
    existing_lines: list[str] = []

    if not gitignore_path.is_file():
        findings.append(
            Finding(
                category="gitignore",
                severity=Severity.MEDIUM,
                source="gitignore",
                location=".gitignore",
                rule="missing-gitignore",
                excerpt="No .gitignore file found",
                recommendation=(
                    "Add a .gitignore covering .env, *.key, *.pem, and local auth files."
                ),
            )
        )
    else:
        raw_text = gitignore_path.read_text(encoding="utf-8-sig", errors="replace")
        for line in raw_text.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or stripped.startswith("!"):
                continue
            existing_lines.append(stripped.lstrip("/").lower())

        for label, equivalents in _DEFAULT_GITIGNORE_CHECKS:
            if not any(eq.lower() in existing_lines for eq in equivalents):
                findings.append(
                    Finding(
                        category="gitignore",
                        severity=Severity.LOW,
                        source="gitignore",
                        location=".gitignore",
                        rule="missing-ignore-pattern",
                        excerpt=label,
                        recommendation=f"Consider adding '{label}' to .gitignore.",
                    )
                )

        for pattern in extra_patterns:
            normalized = pattern.strip().lstrip("/").lower()
            if normalized and normalized not in existing_lines:
                findings.append(
                    Finding(
                        category="gitignore",
                        severity=Severity.LOW,
                        source="gitignore",
                        location=".gitignore",
                        rule="missing-custom-ignore-pattern",
                        excerpt=pattern,
                        recommendation=f"Add '{pattern}' to .gitignore.",
                    )
                )

    for rel_path in tracked_files:
        name = Path(rel_path).name.lower()
        if _is_sensitive_filename(rel_path):
            findings.append(
                Finding(
                    category="tracked-secret-file",
                    severity=Severity.HIGH,
                    source="git-index",
                    location=rel_path,
                    rule="tracked-sensitive-filename",
                    excerpt=name,
                    recommendation=(
                        f"Stop tracking '{rel_path}' with `git rm --cached \"{rel_path}\"`, "
                        "add it to .gitignore, and scrub history if it held secrets."
                    ),
                )
            )

    return findings


def _build_suggestions(findings: list[Finding], is_repo: bool) -> list[str]:
    categories = {item.category for item in findings}
    suggestions: list[str] = []
    if "git-email" in categories:
        suggestions.append(
            'Inspect commit headers: git log --all --format="%h %an <%ae> | %cn <%ce>"'
        )
        suggestions.append(
            "Use a GitHub noreply email: "
            'git config user.email "<id>+<username>@users.noreply.github.com"'
        )
    if "tracked-secret-file" in categories:
        suggestions.append(
            'Untrack sensitive files without deleting locally: git rm --cached "<path>"'
        )
    if is_repo and any(
        item.source == "git-history" and item.category in ("secret", "custom-term", "local-path")
        for item in findings
    ):
        suggestions.append(
            "Back up the repository, rotate any leaked credentials, and rewrite history "
            "with `git filter-repo` before making the repository public."
        )
    if "secret" in categories:
        suggestions.append(
            "Revoke and rotate every flagged credential before publishing; deleting a file "
            "in a new commit does not remove it from git history."
        )
    if "gitignore" in categories:
        suggestions.append(
            "Review .gitignore and add missing patterns for .env, *.key, *.pem, "
            "and auth JSON files."
        )
    return suggestions


def load_sensitive_terms_file(path: Path) -> list[str]:
    """Load newline-delimited sensitive terms from a local file, skipping comments."""
    if not path.is_file():
        raise ConfigError(f"Sensitive terms file not found: {path}")
    terms: list[str] = []
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        terms.append(line)
    return terms


def _dedupe_findings(findings: list[Finding]) -> list[Finding]:
    seen: set[tuple[str, str, str, str, str, str | None, int | None]] = set()
    unique: list[Finding] = []
    for item in findings:
        key = (
            item.category,
            item.source,
            item.location,
            item.rule,
            item.excerpt,
            item.commit,
            item.line,
        )
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique


def run_audit(
    root: Path,
    config: AppConfig,
    *,
    scan_all: bool = False,
    scan_history: bool | None = None,
    check_gitignore: bool | None = None,
    extra_sensitive_terms: list[str] | None = None,
    max_commits: int | None = None,
    baseline_fingerprints: set[str] | None = None,
    proposed_rules: dict[Path, str] | None = None,
) -> AuditReport:
    """Run privacy and public-readiness checks on files, git history, and .gitignore."""
    if max_commits is not None and max_commits <= 0:
        raise ConfigError("--max-commits must be a positive integer.")
    root_resolved = root.resolve()
    use_git = git_available()
    in_git_repo = use_git and is_git_repo(root_resolved)
    should_scan_history = config.audit.scan_git_history if scan_history is None else scan_history
    should_check_gitignore = (
        config.audit.check_gitignore if check_gitignore is None else check_gitignore
    )

    sensitive_terms = list(
        dict.fromkeys([*config.audit.sensitive_terms, *(extra_sensitive_terms or [])])
    )
    report = AuditReport(root=str(root_resolved), is_git_repo=in_git_repo)
    findings: list[Finding] = []

    if should_scan_history and not use_git:
        report.errors.append("Git executable not found; skipped git history scan.")

    config_rel: str | None = None
    if config.config_path is not None:
        try:
            config_rel = config.config_path.resolve().relative_to(root_resolved).as_posix()
        except ValueError:
            config_rel = None

    # 1. Scan workspace / rule files.
    files_to_scan = _collect_files_to_scan(root_resolved, config, scan_all=scan_all)
    report.scanned_files = files_to_scan
    for rel_path in files_to_scan:
        full_path = root_resolved / rel_path
        try:
            text = full_path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError as exc:
            report.errors.append(f"Could not read {rel_path}: {exc}")
            continue
        skip_custom_for_file = config_rel is not None and rel_path == config_rel
        for line_num, line_text in enumerate(text.splitlines(), start=1):
            findings.extend(
                _scan_line(
                    line_text,
                    source="file",
                    location=f"{rel_path}:{line_num}",
                    sensitive_terms=sensitive_terms,
                    allowed_paths=config.audit.allowed_paths,
                    skip_custom_terms=skip_custom_for_file,
                    line_number=line_num,
                )
            )

    # Check the exact text destined for each tool, even if an input was
    # excluded from the workspace scan or changed since it was rendered.
    for path, text in (proposed_rules or {}).items():
        rel_path = path.relative_to(root_resolved).as_posix()
        for line_num, line_text in enumerate(text.splitlines(), start=1):
            findings.extend(
                _scan_line(
                    line_text,
                    source="rendered",
                    location=f"proposed {rel_path}:{line_num}",
                    sensitive_terms=sensitive_terms,
                    allowed_paths=config.audit.allowed_paths,
                    line_number=line_num,
                )
            )

    # 2. Check .gitignore and tracked sensitive filenames.
    tracked_files = list_tracked_files(root_resolved) if in_git_repo else []
    if should_check_gitignore:
        findings.extend(
            _check_gitignore(root_resolved, config.audit.extra_gitignore_patterns, tracked_files)
        )

    # 3. Scan git history (author/committer emails + added lines).
    if in_git_repo and should_scan_history:
        commits = get_commit_metadata(root_resolved, max_commits=max_commits)
        report.scanned_commits = len(commits)

        email_hits: dict[str, list[str]] = defaultdict(list)
        for meta in commits:
            for email in (meta.author_email, meta.committer_email):
                if not _is_safe_email(email, config.audit.allowed_emails):
                    key = email.strip().lower()
                    if meta.short_hash not in email_hits[key]:
                        email_hits[key].append(meta.short_hash)

        for email_addr, hashes in sorted(email_hits.items()):
            sample = ", ".join(hashes[:3])
            suffix = f" (+{len(hashes) - 3} more)" if len(hashes) > 3 else ""
            findings.append(
                Finding(
                    category="git-email",
                    severity=Severity.MEDIUM,
                    source="git-history",
                    location=f"{len(hashes)} commit(s): {sample}{suffix}",
                    rule="non-noreply-commit-email",
                    excerpt=email_addr,
                    recommendation=(
                        "Verify whether you want this email public. If not, switch to a "
                        "noreply email and rewrite commit metadata before publishing."
                    ),
                    commit=hashes[0],
                )
            )

        ignore_patterns = [*config.audit.ignore_paths, *_load_guardignore_patterns(root_resolved)]
        for added in iter_added_lines(root_resolved, max_commits=max_commits):
            if _matches_ignore(added.file_path, ignore_patterns):
                continue
            skip_custom_for_file = config_rel is not None and added.file_path == config_rel
            loc_line = f":{added.line}" if added.line is not None else ""
            findings.extend(
                _scan_line(
                    added.content,
                    source="git-history",
                    location=f"{added.short_hash}:{added.file_path}{loc_line}",
                    sensitive_terms=sensitive_terms,
                    allowed_paths=config.audit.allowed_paths,
                    skip_custom_terms=skip_custom_for_file,
                    commit=added.short_hash,
                    line_number=added.line,
                )
            )

    deduped = _dedupe_findings(findings)
    deduped.sort(key=lambda item: (-item.severity.rank, item.category, item.location, item.rule))
    report.findings = deduped
    report.suggestions = _build_suggestions(deduped, is_repo=in_git_repo)
    if baseline_fingerprints:
        report = apply_baseline(report, baseline_fingerprints)
    return report


def run_staged_audit(
    root: Path,
    config: AppConfig,
    *,
    extra_sensitive_terms: list[str] | None = None,
    baseline_fingerprints: set[str] | None = None,
) -> AuditReport:
    """Fast audit scanning only Git staged added lines and staged sensitive filenames."""
    root_resolved = root.resolve()
    use_git = git_available()
    in_git_repo = use_git and is_git_repo(root_resolved)
    report = AuditReport(root=str(root_resolved), is_git_repo=in_git_repo, mode="staged")
    if not in_git_repo:
        report.errors.append(
            "Git repository not detected (or git unavailable); skipped staged scan."
        )
        return report

    config_rel: str | None = None
    if config.config_path is not None:
        try:
            config_rel = config.config_path.resolve().relative_to(root_resolved).as_posix()
        except ValueError:
            config_rel = None

    sensitive_terms = list(
        dict.fromkeys([*config.audit.sensitive_terms, *(extra_sensitive_terms or [])])
    )
    staged_files = [
        path for path in list_staged_files(root_resolved)
        if not _matches_ignore(path, config.audit.ignore_paths)
    ]
    report.scanned_files = staged_files
    findings: list[Finding] = []

    for rel_path in staged_files:
        if _is_sensitive_filename(rel_path):
            findings.append(
                Finding(
                    category="tracked-secret-file",
                    severity=Severity.HIGH,
                    source="git-index",
                    location=rel_path,
                    rule="staged-sensitive-filename",
                    excerpt=Path(rel_path).name.lower(),
                    recommendation=(
                        f"Unstage '{rel_path}' with `git reset HEAD -- \"{rel_path}\"` "
                        "and add it to .gitignore."
                    ),
                )
            )

    for added in iter_staged_added_lines(root_resolved):
        if _matches_ignore(added.file_path, config.audit.ignore_paths):
            continue
        skip_custom = config_rel is not None and added.file_path == config_rel
        loc_line = f":{added.line}" if added.line is not None else ""
        findings.extend(
            _scan_line(
                added.content,
                source="staged",
                location=f"{added.file_path}{loc_line}",
                sensitive_terms=sensitive_terms,
                allowed_paths=config.audit.allowed_paths,
                skip_custom_terms=skip_custom,
                commit="staged",
                line_number=added.line,
            )
        )

    deduped = _dedupe_findings(findings)
    deduped.sort(key=lambda item: (-item.severity.rank, item.category, item.location, item.rule))
    report.findings = deduped
    report.suggestions = _build_suggestions(deduped, is_repo=True)
    if baseline_fingerprints:
        report = apply_baseline(report, baseline_fingerprints)
    return report
