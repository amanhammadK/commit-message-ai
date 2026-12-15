"""Data models for diff parsing, AST analysis, commit generation, and linting."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class DiffHunk:
    """A single unified diff hunk."""

    old_start: int
    old_count: int
    new_start: int
    new_count: int
    header_context: str = ""
    added_lines: tuple[str, ...] = ()
    removed_lines: tuple[str, ...] = ()
    context_lines: tuple[str, ...] = ()


@dataclass(frozen=True)
class DiffFile:
    """Parsed metadata and hunks for a single changed file."""

    old_path: str | None
    new_path: str | None
    status: str  # added, deleted, modified, renamed
    is_binary: bool = False
    additions: int = 0
    deletions: int = 0
    hunks: tuple[DiffHunk, ...] = ()

    @property
    def path(self) -> str:
        """Primary path representing this file change."""
        return self.new_path or self.old_path or ""

    @property
    def added_lines(self) -> list[str]:
        lines: list[str] = []
        for hunk in self.hunks:
            lines.extend(hunk.added_lines)
        return lines

    @property
    def removed_lines(self) -> list[str]:
        lines: list[str] = []
        for hunk in self.hunks:
            lines.extend(hunk.removed_lines)
        return lines

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "old_path": self.old_path,
            "new_path": self.new_path,
            "status": self.status,
            "is_binary": self.is_binary,
            "additions": self.additions,
            "deletions": self.deletions,
            "hunk_count": len(self.hunks),
        }


@dataclass(frozen=True)
class ParsedDiff:
    """Structured representation of a unified diff."""

    files: tuple[DiffFile, ...] = ()

    @property
    def total_additions(self) -> int:
        return sum(f.additions for f in self.files)

    @property
    def total_deletions(self) -> int:
        return sum(f.deletions for f in self.files)

    @property
    def is_empty(self) -> bool:
        return len(self.files) == 0


@dataclass(frozen=True)
class BreakingChange:
    """A detected API or CLI breaking change."""

    kind: str  # removed_function, removed_class, removed_method, signature_changed, removed_cli_flag, removed_export
    symbol: str
    file_path: str
    detail: str

    def to_dict(self) -> dict[str, str]:
        return {
            "kind": self.kind,
            "symbol": self.symbol,
            "file_path": self.file_path,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class SymbolChanges:
    """Summary of public and notable symbol changes across a diff."""

    added_functions: tuple[str, ...] = ()
    removed_functions: tuple[str, ...] = ()
    modified_functions: tuple[str, ...] = ()
    added_classes: tuple[str, ...] = ()
    removed_classes: tuple[str, ...] = ()
    modified_classes: tuple[str, ...] = ()
    added_cli_flags: tuple[str, ...] = ()
    removed_cli_flags: tuple[str, ...] = ()
    breaking_changes: tuple[BreakingChange, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "added_functions": list(self.added_functions),
            "removed_functions": list(self.removed_functions),
            "modified_functions": list(self.modified_functions),
            "added_classes": list(self.added_classes),
            "removed_classes": list(self.removed_classes),
            "modified_classes": list(self.modified_classes),
            "added_cli_flags": list(self.added_cli_flags),
            "removed_cli_flags": list(self.removed_cli_flags),
            "breaking_changes": [b.to_dict() for b in self.breaking_changes],
        }


@dataclass(frozen=True)
class CommitAnalysis:
    """Complete analysis of a diff before formatting into a commit message."""

    change_type: str
    scope: str | None
    breaking_changes: tuple[BreakingChange, ...]
    symbol_changes: SymbolChanges
    files: tuple[DiffFile, ...]
    type_scores: dict[str, float] = field(default_factory=dict)
    reasons: tuple[str, ...] = ()
    total_additions: int = 0
    total_deletions: int = 0

    @property
    def is_breaking(self) -> bool:
        return len(self.breaking_changes) > 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "change_type": self.change_type,
            "scope": self.scope,
            "is_breaking": self.is_breaking,
            "breaking_changes": [b.to_dict() for b in self.breaking_changes],
            "symbol_changes": self.symbol_changes.to_dict(),
            "files": [f.to_dict() for f in self.files],
            "type_scores": dict(self.type_scores),
            "reasons": list(self.reasons),
            "total_additions": self.total_additions,
            "total_deletions": self.total_deletions,
        }


@dataclass(frozen=True)
class CommitProposal:
    """Generated Conventional Commit proposal."""

    change_type: str
    scope: str | None
    breaking: bool
    subject: str
    body: str
    footers: tuple[str, ...]
    header: str
    message: str
    analysis: CommitAnalysis
    refined_by_llm: bool = False
    llm_provider: str | None = None
    llm_warning: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "change_type": self.change_type,
            "scope": self.scope,
            "breaking": self.breaking,
            "subject": self.subject,
            "header": self.header,
            "body": self.body,
            "footers": list(self.footers),
            "message": self.message,
            "refined_by_llm": self.refined_by_llm,
            "llm_provider": self.llm_provider,
            "llm_warning": self.llm_warning,
            "analysis": self.analysis.to_dict(),
        }


@dataclass(frozen=True)
class LintIssue:
    """A single Conventional Commit validation issue."""

    code: str
    severity: str  # error, warning
    message: str
    line: int = 1
    hint: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity,
            "message": self.message,
            "line": self.line,
            "hint": self.hint,
        }


@dataclass(frozen=True)
class LintResult:
    """Result of linting a commit message."""

    valid: bool
    header: str
    commit_type: str | None = None
    scope: str | None = None
    breaking: bool = False
    subject: str | None = None
    issues: tuple[LintIssue, ...] = ()
    skipped_reason: str | None = None

    @property
    def errors(self) -> list[LintIssue]:
        return [i for i in self.issues if i.severity == "error"]

    @property
    def warnings(self) -> list[LintIssue]:
        return [i for i in self.issues if i.severity == "warning"]

    def to_dict(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "header": self.header,
            "commit_type": self.commit_type,
            "scope": self.scope,
            "breaking": self.breaking,
            "subject": self.subject,
            "skipped_reason": self.skipped_reason,
            "issues": [i.to_dict() for i in self.issues],
        }
