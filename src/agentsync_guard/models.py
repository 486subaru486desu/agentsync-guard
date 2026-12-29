"""Core data models for sync and privacy audit results."""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class Severity(str, Enum):
    """Finding severity level."""

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"

    @property
    def rank(self) -> int:
        return {
            Severity.LOW: 1,
            Severity.MEDIUM: 2,
            Severity.HIGH: 3,
        }[self]


@dataclass(frozen=True)
class Finding:
    """A single privacy or security issue discovered by the auditor."""

    category: str
    severity: Severity
    source: str
    location: str
    rule: str
    excerpt: str
    recommendation: str
    commit: str | None = None
    line: int | None = None

    def fingerprint(self) -> str:
        """Compute a stable SHA-256 fingerprint suitable for baseline suppression.

        For workspace file findings, line numbers are omitted so unrelated edits
        above a finding do not invalidate the baseline entry.
        """
        loc_no_line = (
            self.location.rsplit(":", 1)[0] if self.line is not None else self.location
        )
        if self.category == "git-email":
            identity = f"{self.category}|{self.rule}|{self.excerpt.lower()}"
        elif self.source == "git-history" and self.commit:
            identity = f"{self.category}|{self.rule}|{self.commit}|{loc_no_line}|{self.excerpt}"
        else:
            identity = f"{self.category}|{self.rule}|{self.source}|{loc_no_line}|{self.excerpt}"
        return hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16]

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["severity"] = self.severity.value
        data["fingerprint"] = self.fingerprint()
        return data


@dataclass
class AuditReport:
    """Aggregated result of a privacy and repository readiness audit."""

    root: str
    is_git_repo: bool
    scanned_files: list[str] = field(default_factory=list)
    scanned_commits: int = 0
    findings: list[Finding] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    suppressed_count: int = 0
    mode: str = "audit"

    def count_by_severity(self, severity: Severity) -> int:
        return sum(1 for item in self.findings if item.severity == severity)

    @property
    def high_count(self) -> int:
        return self.count_by_severity(Severity.HIGH)

    @property
    def medium_count(self) -> int:
        return self.count_by_severity(Severity.MEDIUM)

    @property
    def low_count(self) -> int:
        return self.count_by_severity(Severity.LOW)

    @property
    def verdict(self) -> str:
        if self.high_count > 0:
            return "FAIL"
        if self.medium_count > 0 or self.low_count > 0:
            return "WARN"
        return "PASS"

    def exceeds_threshold(self, fail_on: Severity | None) -> bool:
        if fail_on is None:
            return False
        return any(item.severity.rank >= fail_on.rank for item in self.findings)

    def to_dict(self) -> dict[str, Any]:
        return {
            "root": self.root,
            "mode": self.mode,
            "is_git_repo": self.is_git_repo,
            "verdict": self.verdict,
            "scanned_files": self.scanned_files,
            "scanned_commits": self.scanned_commits,
            "suppressed_count": self.suppressed_count,
            "summary": {
                "high": self.high_count,
                "medium": self.medium_count,
                "low": self.low_count,
                "total": len(self.findings),
            },
            "findings": [item.to_dict() for item in self.findings],
            "suggestions": self.suggestions,
            "errors": self.errors,
        }


@dataclass(frozen=True)
class SyncResult:
    """Outcome for a single rule target during sync, status, or pull."""

    name: str
    path: str
    status: str
    diff: str = ""
    message: str = ""
