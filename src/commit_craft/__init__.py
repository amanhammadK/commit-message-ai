"""commit-craft: diff-aware Conventional Commit generator and commit-msg linter."""

from __future__ import annotations

__version__ = "0.1.0"

from .analyzer import analyze_diff
from .generator import generate_commit_message
from .linter import lint_commit_message
from .models import (
    BreakingChange,
    CommitAnalysis,
    CommitProposal,
    DiffFile,
    DiffHunk,
    LintIssue,
    LintResult,
    ParsedDiff,
)

__all__ = [
    "__version__",
    "BreakingChange",
    "CommitAnalysis",
    "CommitProposal",
    "DiffFile",
    "DiffHunk",
    "LintIssue",
    "LintResult",
    "ParsedDiff",
    "analyze_diff",
    "generate_commit_message",
    "lint_commit_message",
]
