"""Conventional Commit message generator backed by diff and AST analysis."""

from __future__ import annotations

import posixpath
import re

from .analyzer import ContentProvider, analyze_diff, classify_file_category
from .models import CommitAnalysis, CommitProposal, DiffFile, ParsedDiff

_ACRONYMS = {
    "CLI",
    "AST",
    "API",
    "HTTP",
    "HTTPS",
    "JSON",
    "SQL",
    "URL",
    "CI",
    "CD",
    "README",
    "LLM",
}


def _humanize_identifier(name: str) -> str:
    """Convert snake_case or CamelCase symbol name into a concise readable label."""
    if name.startswith("-"):
        return f"`{name}`"
    # Insert space before capitals in CamelCase
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)
    spaced = spaced.replace("_", " ").replace("-", " ").strip()
    words = spaced.split()
    out: list[str] = []
    for w in words:
        upper = w.upper()
        if upper in _ACRONYMS:
            out.append(upper)
        else:
            out.append(w.lower())
    return " ".join(out)


def _format_name_list(names: tuple[str, ...], *, limit: int = 2) -> str:
    if not names:
        return ""
    shown = list(names[:limit])
    if len(names) == 1:
        return shown[0]
    if len(names) == 2:
        return f"{shown[0]} and {shown[1]}"
    return f"{shown[0]}, {shown[1]}, and {len(names) - 2} more"


def _stem_label(path: str) -> str:
    base = posixpath.basename(path.replace("\\", "/"))
    stem = posixpath.splitext(base)[0]
    if stem.lower() == "readme":
        return "README"
    return stem.replace("_", " ").replace("-", " ")


def _build_subject(analysis: CommitAnalysis) -> str:
    ctype = analysis.change_type
    sym = analysis.symbol_changes
    files = analysis.files

    if not files:
        return "update repository files"

    # Non-code categories
    if ctype == "docs":
        if len(files) == 1:
            base = posixpath.basename(files[0].path)
            action = "add" if files[0].status == "added" else "update"
            if base.lower().startswith("readme"):
                return f"{action} README documentation"
            return f"{action} {_stem_label(files[0].path)} documentation"
        return "update project documentation"

    if ctype == "test":
        added_tests = [f for f in files if f.status == "added"]
        if len(files) == 1:
            stem = _stem_label(files[0].path)
            if stem.startswith("test "):
                stem = stem[5:]
            action = "add" if files[0].status == "added" else "update"
            return f"{action} tests for {stem}"
        if len(added_tests) == len(files):
            return f"add test coverage across {len(files)} modules"
        return "update test suite"

    if ctype == "ci":
        if len(files) == 1:
            action = "add" if files[0].status == "added" else "update"
            return f"{action} {_stem_label(files[0].path)} workflow"
        return "update CI workflow configuration"

    if ctype == "build":
        if len(files) == 1:
            base = posixpath.basename(files[0].path)
            action = "add" if files[0].status == "added" else "update"
            return f"{action} build configuration in {base}"
        return "update build and dependency configuration"

    if ctype == "chore":
        if len(files) == 1:
            base = posixpath.basename(files[0].path)
            action = "add" if files[0].status == "added" else "update"
            return f"{action} {base}"
        return "update repository configuration"

    # Source code categories: feat, fix, perf, refactor
    code_files = [f for f in files if classify_file_category(f.path) == "code"] or list(files)

    if ctype == "feat":
        if sym.added_cli_flags and not sym.added_classes and len(sym.added_functions) <= 1:
            flags_str = _format_name_list(sym.added_cli_flags, limit=2)
            return (
                f"add {flags_str} CLI option"
                if len(sym.added_cli_flags) == 1
                else f"add {flags_str} CLI options"
            )
        if sym.added_classes:
            cls_str = _format_name_list(sym.added_classes, limit=2)
            return f"add {cls_str}"
        if sym.added_functions:
            fn_str = _format_name_list(sym.added_functions, limit=2)
            return f"add {fn_str}"
        added_files = [f for f in code_files if f.status == "added"]
        if len(added_files) == 1:
            return f"add {_stem_label(added_files[0].path)} module"
        if len(added_files) > 1:
            return f"add {len(added_files)} new modules"
        return f"add new functionality to {_stem_label(code_files[0].path)}"

    if ctype == "fix":
        if sym.modified_functions:
            fn_str = _format_name_list(sym.modified_functions, limit=2)
            return f"handle edge cases in {fn_str}"
        if sym.modified_classes:
            cls_str = _format_name_list(sym.modified_classes, limit=2)
            return f"fix behavior in {cls_str}"
        if len(code_files) == 1:
            return f"fix issue in {_stem_label(code_files[0].path)}"
        return "resolve bugs across affected modules"

    if ctype == "perf":
        if sym.modified_functions:
            fn_str = _format_name_list(sym.modified_functions, limit=2)
            return f"optimize {fn_str}"
        if sym.modified_classes:
            cls_str = _format_name_list(sym.modified_classes, limit=2)
            return f"optimize {cls_str}"
        if len(code_files) == 1:
            return f"optimize {_stem_label(code_files[0].path)}"
        return "improve runtime performance"

    # refactor
    if sym.removed_functions and not sym.added_functions:
        fn_str = _format_name_list(sym.removed_functions, limit=2)
        return f"remove deprecated {fn_str}"
    if sym.removed_classes and not sym.added_classes:
        cls_str = _format_name_list(sym.removed_classes, limit=2)
        return f"remove {cls_str}"
    if sym.removed_cli_flags and not sym.added_cli_flags:
        fl_str = _format_name_list(sym.removed_cli_flags, limit=2)
        return f"remove {fl_str} CLI option"
    if len(code_files) == 1 and code_files[0].status == "renamed":
        return f"rename {_stem_label(code_files[0].old_path or '')} to {_stem_label(code_files[0].path)}"
    if sym.modified_functions:
        fn_str = _format_name_list(sym.modified_functions, limit=2)
        return f"simplify {fn_str}"
    if sym.modified_classes:
        cls_str = _format_name_list(sym.modified_classes, limit=2)
        return f"restructure {cls_str}"
    if len(code_files) == 1:
        return f"refactor {_stem_label(code_files[0].path)}"
    return f"refactor implementation across {len(code_files)} files"


def _fit_subject(prefix: str, subject: str, max_length: int) -> str:
    """Clean and fit subject so `prefix + subject` fits within `max_length`."""
    cleaned = " ".join(subject.strip().split()).rstrip(".")
    if not cleaned:
        cleaned = "update files"
    # Ensure lowercase start unless first token is a known acronym or backtick
    first_word = cleaned.split(" ", 1)[0]
    if first_word.upper() not in _ACRONYMS and not first_word.startswith("`"):
        cleaned = cleaned[0].lower() + cleaned[1:]

    budget = max(12, max_length - len(prefix))
    if len(cleaned) <= budget:
        return cleaned

    # Trim on word boundary cleanly without leaving dangling prepositions
    trimmed = cleaned[:budget].rsplit(" ", 1)[0].rstrip(" ,;:-.")
    while trimmed.split()[-1:] and trimmed.split()[-1].lower() in (
        "in",
        "to",
        "for",
        "of",
        "and",
        "or",
        "with",
        "across",
    ):
        parts = trimmed.rsplit(" ", 1)
        if len(parts) < 2:
            break
        trimmed = parts[0].rstrip(" ,;:-.")
    return trimmed or cleaned[:budget].rstrip(".")


def _build_body(analysis: CommitAnalysis) -> str:
    bullets: list[str] = []
    sym = analysis.symbol_changes

    if sym.added_classes:
        bullets.append(f"- Add classes: {', '.join(sym.added_classes[:5])}")
    if sym.added_functions:
        bullets.append(f"- Add functions: {', '.join(sym.added_functions[:6])}")
    if sym.added_cli_flags:
        bullets.append(f"- Add CLI options: {', '.join(sym.added_cli_flags[:6])}")
    if sym.modified_classes:
        bullets.append(f"- Update classes: {', '.join(sym.modified_classes[:5])}")
    if sym.modified_functions:
        bullets.append(f"- Update functions: {', '.join(sym.modified_functions[:6])}")
    if sym.removed_classes:
        bullets.append(f"- Remove classes: {', '.join(sym.removed_classes[:5])}")
    if sym.removed_functions:
        bullets.append(f"- Remove functions: {', '.join(sym.removed_functions[:6])}")
    if sym.removed_cli_flags:
        bullets.append(f"- Remove CLI options: {', '.join(sym.removed_cli_flags[:6])}")

    # File-level summary if multiple files or no AST symbols extracted
    if len(analysis.files) > 1 or not bullets:
        shown: list[DiffFile] = list(analysis.files[:6])
        for f in shown:
            stat = f"+{f.additions}/-{f.deletions}" if not f.is_binary else "binary"
            if f.status == "renamed" and f.old_path:
                bullets.append(f"- Rename `{f.old_path}` -> `{f.path}` ({stat})")
            else:
                verb = {
                    "added": "Add",
                    "deleted": "Delete",
                    "modified": "Update",
                    "renamed": "Rename",
                }.get(f.status, "Update")
                bullets.append(f"- {verb} `{f.path}` ({stat})")
        if len(analysis.files) > 6:
            bullets.append(f"- ...and {len(analysis.files) - 6} more file(s)")

    return "\n".join(bullets)


def _build_footers(analysis: CommitAnalysis) -> tuple[str, ...]:
    if not analysis.breaking_changes:
        return ()
    if len(analysis.breaking_changes) == 1:
        return (f"BREAKING CHANGE: {analysis.breaking_changes[0].detail}",)
    lines = ["BREAKING CHANGE: Public interface updated with incompatible removals/changes:"]
    for bc in analysis.breaking_changes:
        lines.append(f"- {bc.detail}")
    return ("\n".join(lines),)


def format_commit_message(header: str, body: str, footers: tuple[str, ...]) -> str:
    """Assemble Conventional Commit header, optional body, and optional footers."""
    sections = [header]
    if body.strip():
        sections.append(body.strip())
    if footers:
        sections.append("\n\n".join(f.strip() for f in footers if f.strip()))
    return "\n\n".join(sections)


def generate_commit_message(
    diff: str | ParsedDiff,
    *,
    content_provider: ContentProvider | None = None,
    type_override: str | None = None,
    scope_override: str | None = None,
    no_scope: bool = False,
    include_body: bool = True,
    max_length: int = 72,
) -> CommitProposal:
    """Generate a Conventional Commit proposal from a unified diff."""
    analysis = analyze_diff(
        diff,
        content_provider=content_provider,
        scope_override=scope_override,
        no_scope=no_scope,
        type_override=type_override,
    )

    scope_part = f"({analysis.scope})" if analysis.scope else ""
    bang = "!" if analysis.is_breaking else ""
    prefix = f"{analysis.change_type}{scope_part}{bang}: "

    raw_subject = _build_subject(analysis)
    subject = _fit_subject(prefix, raw_subject, max_length=max_length)
    header = f"{prefix}{subject}"

    body = _build_body(analysis) if include_body else ""
    footers = _build_footers(analysis)
    message = format_commit_message(header, body, footers)

    return CommitProposal(
        change_type=analysis.change_type,
        scope=analysis.scope,
        breaking=analysis.is_breaking,
        subject=subject,
        body=body,
        footers=footers,
        header=header,
        message=message,
        analysis=analysis,
    )
