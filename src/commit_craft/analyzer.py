"""Heuristic diff classifier, scope inferrer, and AST-backed analyzer."""

from __future__ import annotations

import posixpath
import re
from collections import Counter
from typing import Callable

from .ast_analyzer import (
    analyze_python_ast_pair,
    analyze_python_diff_file,
    merge_symbol_changes,
)
from .diff_parser import parse_unified_diff
from .models import CommitAnalysis, DiffFile, ParsedDiff, SymbolChanges

ContentProvider = Callable[[str], tuple[str | None, str | None]]

_DOC_EXTENSIONS = {".md", ".rst", ".txt", ".adoc", ".mdx"}
_DOC_FILENAMES = {
    "readme",
    "changelog",
    "changes",
    "contributing",
    "license",
    "copying",
    "authors",
    "security",
    "code_of_conduct",
    "history",
}
_BUILD_FILENAMES = {
    "pyproject.toml",
    "setup.py",
    "setup.cfg",
    "dockerfile",
    "makefile",
    "cmakelists.txt",
    "package.json",
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "cargo.toml",
    "cargo.lock",
    "go.mod",
    "go.sum",
    "pipfile",
    "pipfile.lock",
    "poetry.lock",
    "uv.lock",
    "manifest.in",
    "tox.ini",
    "noxfile.py",
}
_CHORE_FILENAMES = {
    ".gitignore",
    ".gitattributes",
    ".editorconfig",
    ".pre-commit-config.yaml",
    ".ruff.toml",
    "ruff.toml",
    ".flake8",
    ".pylintrc",
    ".coveragerc",
    ".env.example",
    ".python-version",
    ".nvmrc",
    ".tool-versions",
    "dependabot.yml",
}
_CI_PATH_PREFIXES = (
    ".github/workflows/",
    ".github/actions/",
    ".circleci/",
    ".buildkite/",
)
_CI_FILENAMES = {
    ".gitlab-ci.yml",
    ".travis.yml",
    "jenkinsfile",
    "azure-pipelines.yml",
    "bitbucket-pipelines.yml",
}

_WRAPPER_DIRS = {"src", "lib", "pkg", "packages", "app", "apps", "internal", "cmd"}
_REDUNDANT_SCOPES: dict[str, set[str]] = {
    "docs": {"docs", "doc", "readme"},
    "test": {"test", "tests", "spec", "specs"},
    "ci": {"ci", "workflows", "github"},
    "build": {"build", "packaging"},
    "chore": {"chore", "config"},
}

_PERF_PATTERNS = (
    re.compile(r"\blru_cache\b|\bcache\b|\bmemoiz", re.IGNORECASE),
    re.compile(r"\b__slots__\b|\bbisect\b|\bdeque\b|\bheapq\b"),
    re.compile(r"\bre\.compile\b|\bprecompil|\bbatch\b|\bchunk\b|\bpool\b", re.IGNORECASE),
    re.compile(r"\bperf(?:ormance)?\b|\boptimi[sz]|\bfaster\b|\bspeedup\b|\bO\(1\)", re.IGNORECASE),
)

_FIX_PATTERNS = (
    re.compile(r"\b(?:fix(?:es|ed)?|bug|hotfix|workaround|regression)\b", re.IGNORECASE),
    re.compile(r"\b(?:is None|is not None|isinstance\(|len\([^)]+\)\s*(?:==|<=|<|>=|>)\s*0)\b"),
    re.compile(r"\b(?:try:|except\s+|raise\s+\w+Error|ValueError|TypeError|KeyError|IndexError)\b"),
    re.compile(
        r"\b(?:guard|fallback|sanitize|escape|clamp|validate|prevent|handle)\b", re.IGNORECASE
    ),
)

_REFACTOR_PATTERNS = (
    re.compile(
        r"\b(?:refactor|extract|rename|simplif|clean(?:up)?|deduplicat|consolidat)\b", re.IGNORECASE
    ),
)

_SCOPE_CLEAN_RE = re.compile(r"[^a-z0-9._-]+")


def _normalize_repo_path(path: str) -> str:
    norm = path.replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    return norm.lstrip("/")


def classify_file_category(path: str) -> str:
    """Classify a repository-relative path into docs, test, ci, build, chore, or code."""
    norm = _normalize_repo_path(path)
    lower = norm.lower()
    base = posixpath.basename(lower)
    stem = posixpath.splitext(base)[0]
    ext = posixpath.splitext(base)[1]
    parts = [p for p in lower.split("/") if p]

    # CI files
    if any(lower.startswith(prefix) for prefix in _CI_PATH_PREFIXES) or base in _CI_FILENAMES:
        return "ci"

    # Tests
    if (
        any(p in ("test", "tests", "__tests__", "spec", "specs") for p in parts[:-1])
        or base.startswith("test_")
        or base.endswith("_test.py")
        or base == "conftest.py"
        or ".test." in base
        or ".spec." in base
    ):
        return "test"

    # Build / packaging
    if (
        base in _BUILD_FILENAMES
        or base.startswith("requirements")
        and ext == ".txt"
        or base.startswith("dockerfile")
    ):
        return "build"

    # Docs
    if (
        ext in _DOC_EXTENSIONS
        or stem in _DOC_FILENAMES
        or (len(parts) > 1 and parts[0] in ("docs", "doc", "documentation"))
    ):
        return "docs"

    # Chore / repo config
    if base in _CHORE_FILENAMES or (len(parts) > 1 and parts[0] == ".github"):
        return "chore"

    return "code"


def _normalize_scope(raw: str) -> str | None:
    cleaned = _SCOPE_CLEAN_RE.sub("-", raw.strip().lower()).strip("._-")
    if not cleaned:
        return None
    if not cleaned[0].isalnum():
        return None
    return cleaned[:24]


def _candidate_scope_for_path(path: str, category: str) -> str | None:
    norm = _normalize_repo_path(path)
    parts = [p for p in norm.split("/") if p]
    if not parts:
        return None

    if category == "ci":
        stem = posixpath.splitext(parts[-1])[0]
        return _normalize_scope(stem)

    if category == "test":
        # Strip tests/ prefix and test_ prefix on filename
        idx = 0
        while idx < len(parts) - 1 and parts[idx].lower() in ("test", "tests", "__tests__"):
            idx += 1
        rem = parts[idx:]
        if not rem:
            return None
        if len(rem) > 1:
            return _normalize_scope(rem[0])
        stem = posixpath.splitext(rem[0])[0]
        if stem.startswith("test_"):
            stem = stem[len("test_") :]
        elif stem.endswith("_test"):
            stem = stem[: -len("_test")]
        return _normalize_scope(stem)

    if category in ("docs", "build", "chore"):
        if len(parts) > 1 and parts[0].lower() not in (".github",):
            return _normalize_scope(parts[0])
        stem = posixpath.splitext(parts[-1])[0].lstrip(".")
        return _normalize_scope(stem)

    # Source code path
    rem = list(parts)
    if len(rem) > 1 and rem[0].lower() in _WRAPPER_DIRS:
        rem = rem[1:]

    # If path is <pkg>/<subpkg>/<file.py>, prefer <subpkg> if single pkg root, or <file> if <pkg>/<file.py>
    if len(rem) == 1:
        stem = posixpath.splitext(rem[0])[0]
        if stem == "__init__":
            return None
        return _normalize_scope(stem)

    if len(rem) == 2:
        stem = posixpath.splitext(rem[1])[0]
        if stem in ("__init__", "__main__", "index", "main", "mod"):
            return _normalize_scope(rem[0])
        return _normalize_scope(stem)

    # 3+ segments: <pkg>/<area>/.../<file> -> use <area>
    return _normalize_scope(rem[1])


def infer_scope(files: tuple[DiffFile, ...], change_type: str) -> str | None:
    """Infer a concise Conventional Commit scope from changed file paths."""
    if not files:
        return None

    # Focus on primary category files when code changes dominate
    categories = [classify_file_category(f.path) for f in files]
    if change_type in ("feat", "fix", "perf", "refactor"):
        focus_files = [f for f, cat in zip(files, categories) if cat == "code"]
        if not focus_files:
            focus_files = list(files)
    else:
        focus_files = list(files)

    # Weight candidate scopes by changed lines (minimum weight 1 per file)
    weights: Counter[str] = Counter()
    total_weight = 0
    for f in focus_files:
        cat = classify_file_category(f.path)
        candidate = _candidate_scope_for_path(f.path, cat)
        if not candidate:
            continue
        w = max(1, f.additions + f.deletions)
        weights[candidate] += w
        total_weight += w

    if not weights:
        return None

    top_scope, top_weight = weights.most_common(1)[0]

    # If multiple distinct scopes in same top-level package, check if they share a directory
    if len(weights) > 1 and (top_weight / max(1, total_weight)) < 0.70:
        parent_dirs: set[str] = set()
        for f in focus_files:
            norm = _normalize_repo_path(f.path)
            parts = [p for p in norm.split("/") if p]
            if len(parts) > 1 and parts[0].lower() in _WRAPPER_DIRS:
                parts = parts[1:]
            if len(parts) >= 2:
                parent_dirs.add(parts[0])
        if len(parent_dirs) == 1:
            shared = _normalize_scope(next(iter(parent_dirs)))
            if shared and shared not in _REDUNDANT_SCOPES.get(change_type, set()):
                return shared
        return None

    # Avoid redundant scope like docs(docs) or ci(ci)
    redundant = _REDUNDANT_SCOPES.get(change_type, set())
    if top_scope == change_type or top_scope in redundant:
        return None

    return top_scope


def _count_pattern_hits(lines: list[str], patterns: tuple[re.Pattern[str], ...]) -> int:
    hits = 0
    for line in lines:
        for pat in patterns:
            if pat.search(line):
                hits += 1
                break
    return hits


def analyze_diff(
    diff: str | ParsedDiff,
    *,
    content_provider: ContentProvider | None = None,
    scope_override: str | None = None,
    no_scope: bool = False,
    type_override: str | None = None,
) -> CommitAnalysis:
    """Analyze a unified diff using path, content, and Python AST heuristics."""
    parsed = parse_unified_diff(diff) if isinstance(diff, str) else diff
    if parsed.is_empty:
        return CommitAnalysis(
            change_type=type_override or "chore",
            scope=None if no_scope else scope_override,
            breaking_changes=(),
            symbol_changes=SymbolChanges(),
            files=(),
            type_scores={},
            reasons=("Empty diff",),
            total_additions=0,
            total_deletions=0,
        )

    # Classify each file and run Python AST analysis on non-test Python files
    file_categories: dict[str, str] = {}
    cat_counts: Counter[str] = Counter()
    cat_lines: Counter[str] = Counter()
    per_file_symbols: list[SymbolChanges] = []

    for f in parsed.files:
        cat = classify_file_category(f.path)
        file_categories[f.path] = cat
        cat_counts[cat] += 1
        cat_lines[cat] += max(1, f.additions + f.deletions)

        if f.path.endswith(".py") and cat == "code" and not f.is_binary:
            sym: SymbolChanges | None = None
            if content_provider is not None:
                before_src, after_src = content_provider(f.path)
                if before_src is not None or after_src is not None:
                    sym = analyze_python_ast_pair(f.path, before_src, after_src)
            if sym is None:
                sym = analyze_python_diff_file(f)
            per_file_symbols.append(sym)

    symbols = merge_symbol_changes(per_file_symbols)
    reasons: list[str] = []
    scores: dict[str, float] = {
        "feat": 0.0,
        "fix": 0.0,
        "refactor": 0.0,
        "perf": 0.0,
        "docs": 0.0,
        "test": 0.0,
        "ci": 0.0,
        "build": 0.0,
        "chore": 0.0,
    }

    non_code_cats = {"docs", "test", "ci", "build", "chore"}
    present_cats = set(cat_counts.keys())

    # Pure non-code commits
    if "code" not in present_cats:
        for cat in non_code_cats:
            if cat_counts[cat] > 0:
                scores[cat] += 3.0 + (cat_lines[cat] / max(1, sum(cat_lines.values()))) * 2.0
        # Slight tie-break priority: ci > build > test > docs > chore
        for idx, cat in enumerate(("chore", "docs", "test", "build", "ci")):
            if cat_counts[cat] > 0:
                scores[cat] += idx * 0.05
        best_non_code = max(non_code_cats, key=lambda c: scores[c])
        reasons.append(f"All changed files belong to non-source category `{best_non_code}`")
        chosen_type = type_override or best_non_code
    else:
        code_files = [f for f in parsed.files if file_categories[f.path] == "code"]
        code_added_lines: list[str] = []
        code_removed_lines: list[str] = []
        for f in code_files:
            code_added_lines.extend(f.added_lines)
            code_removed_lines.extend(f.removed_lines)

        new_code_files = [f for f in code_files if f.status == "added"]
        renamed_code_files = [f for f in code_files if f.status == "renamed"]
        deleted_code_files = [f for f in code_files if f.status == "deleted"]
        code_add_count = sum(f.additions for f in code_files)
        code_del_count = sum(f.deletions for f in code_files)

        # Feature signals
        if new_code_files:
            scores["feat"] += 4.0 + min(3.0, len(new_code_files) * 1.0)
            reasons.append(f"Added {len(new_code_files)} new source file(s)")
        new_pub_count = (
            len(symbols.added_functions) + len(symbols.added_classes) + len(symbols.added_cli_flags)
        )
        if new_pub_count > 0:
            scores["feat"] += 3.5 + min(3.0, new_pub_count * 0.8)
            reasons.append(f"Introduced {new_pub_count} new public symbol(s) or CLI flag(s)")
        if code_add_count > 25 and code_add_count > code_del_count * 2.5:
            scores["feat"] += 1.5

        # Performance signals
        perf_hits = _count_pattern_hits(code_added_lines, _PERF_PATTERNS)
        if perf_hits >= 1 and new_pub_count == 0 and not new_code_files:
            scores["perf"] += 3.5 + min(3.0, perf_hits * 1.2)
            reasons.append(f"Detected {perf_hits} performance optimization signal(s)")
        elif perf_hits >= 2:
            scores["perf"] += 2.0 + min(2.0, perf_hits * 0.6)

        # Fix signals
        fix_hits = _count_pattern_hits(code_added_lines, _FIX_PATTERNS)
        if fix_hits >= 1:
            scores["fix"] += 2.2 + min(3.5, fix_hits * 1.1)
            reasons.append(f"Detected {fix_hits} defensive/error-handling signal(s)")
        if (
            not new_code_files
            and new_pub_count == 0
            and len(symbols.removed_functions) == 0
            and len(symbols.removed_classes) == 0
            and 0 < (code_add_count + code_del_count) <= 25
            and (symbols.modified_functions or symbols.modified_classes)
        ):
            scores["fix"] += 1.8
            reasons.append("Small targeted modification inside existing function/class")
        if cat_counts["test"] > 0 and fix_hits >= 1 and not new_code_files:
            scores["fix"] += 1.0
            reasons.append("Includes accompanying regression test updates")

        # Refactor signals
        refactor_hits = _count_pattern_hits(code_added_lines, _REFACTOR_PATTERNS)
        if renamed_code_files:
            scores["refactor"] += 3.5
            reasons.append(f"Renamed {len(renamed_code_files)} source file(s)")
        if deleted_code_files and not new_code_files:
            scores["refactor"] += 2.5
            reasons.append(f"Removed {len(deleted_code_files)} source file(s)")
        if symbols.removed_functions or symbols.removed_classes or symbols.removed_cli_flags:
            scores["refactor"] += 2.2
            reasons.append("Removed existing public API symbols or CLI flags")
        if (
            not new_code_files
            and code_add_count > 0
            and code_del_count > 0
            and 0.45 <= (code_add_count / max(1, code_del_count)) <= 1.9
            and (code_add_count + code_del_count) >= 12
            and fix_hits == 0
            and perf_hits == 0
        ):
            scores["refactor"] += 2.8
            reasons.append("Balanced additions and deletions indicating structural refactoring")
        if refactor_hits >= 1:
            scores["refactor"] += 1.5

        # Fallback baseline if nothing scored strongly
        if max(scores["feat"], scores["fix"], scores["refactor"], scores["perf"]) == 0.0:
            scores["refactor"] = 1.0
            reasons.append("Defaulted to refactor for general code modification")

        chosen_type = type_override or max(
            ("feat", "fix", "perf", "refactor"),
            key=lambda t: scores[t],
        )

    if symbols.breaking_changes:
        reasons.append(f"Detected {len(symbols.breaking_changes)} breaking API/CLI change(s)")

    if no_scope:
        scope = None
    elif scope_override is not None:
        scope = _normalize_scope(scope_override)
    else:
        scope = infer_scope(parsed.files, chosen_type)

    return CommitAnalysis(
        change_type=chosen_type,
        scope=scope,
        breaking_changes=symbols.breaking_changes,
        symbol_changes=symbols,
        files=parsed.files,
        type_scores={k: round(v, 2) for k, v in scores.items() if v > 0},
        reasons=tuple(reasons),
        total_additions=parsed.total_additions,
        total_deletions=parsed.total_deletions,
    )
