"""Unified diff parser supporting `git diff` and standard unified diffs."""

from __future__ import annotations

import re

from .models import DiffFile, DiffHunk, ParsedDiff

_DIFF_GIT_RE = re.compile(r"^diff --git (?:\"a/(.+?)\"|a/(\S+)) (?:\"b/(.+?)\"|b/(\S+))$")
_HUNK_HEADER_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(?:\s?(.*))?$")


def _clean_diff_path(raw: str) -> str | None:
    """Normalize a diff path from ---/+++ lines, stripping a/ or b/ prefixes."""
    value = raw.strip()
    if "\t" in value:
        value = value.split("\t", 1)[0]
    if value.startswith('"') and value.endswith('"') and len(value) >= 2:
        value = value[1:-1]
    if value == "/dev/null":
        return None
    if value.startswith(("a/", "b/")):
        return value[2:]
    return value


def _finalize_file(
    old_path: str | None,
    new_path: str | None,
    status: str | None,
    is_binary: bool,
    hunks: list[DiffHunk],
) -> DiffFile:
    if status is None:
        if old_path is None and new_path is not None:
            status = "added"
        elif old_path is not None and new_path is None:
            status = "deleted"
        elif old_path and new_path and old_path != new_path:
            status = "renamed"
        else:
            status = "modified"

    additions = sum(len(h.added_lines) for h in hunks)
    deletions = sum(len(h.removed_lines) for h in hunks)
    return DiffFile(
        old_path=old_path,
        new_path=new_path,
        status=status,
        is_binary=is_binary,
        additions=additions,
        deletions=deletions,
        hunks=tuple(hunks),
    )


def parse_unified_diff(diff_text: str) -> ParsedDiff:
    """Parse git or standard unified diff text into a structured `ParsedDiff`."""
    if not diff_text or not diff_text.strip():
        return ParsedDiff(files=())

    lines = diff_text.splitlines()
    files: list[DiffFile] = []

    in_file = False
    old_path: str | None = None
    new_path: str | None = None
    status: str | None = None
    is_binary = False
    hunks: list[DiffHunk] = []

    cur_hunk_meta: tuple[int, int, int, int, str] | None = None
    cur_added: list[str] = []
    cur_removed: list[str] = []
    cur_context: list[str] = []

    def flush_hunk() -> None:
        nonlocal cur_hunk_meta, cur_added, cur_removed, cur_context
        if cur_hunk_meta is not None:
            old_start, old_count, new_start, new_count, ctx = cur_hunk_meta
            hunks.append(
                DiffHunk(
                    old_start=old_start,
                    old_count=old_count,
                    new_start=new_start,
                    new_count=new_count,
                    header_context=ctx.strip(),
                    added_lines=tuple(cur_added),
                    removed_lines=tuple(cur_removed),
                    context_lines=tuple(cur_context),
                )
            )
            cur_hunk_meta = None
            cur_added = []
            cur_removed = []
            cur_context = []

    def flush_file() -> None:
        nonlocal in_file, old_path, new_path, status, is_binary, hunks
        flush_hunk()
        if in_file and (old_path is not None or new_path is not None):
            files.append(_finalize_file(old_path, new_path, status, is_binary, hunks))
        in_file = False
        old_path = None
        new_path = None
        status = None
        is_binary = False
        hunks = []

    idx = 0
    total = len(lines)
    while idx < total:
        line = lines[idx]

        # Standard `diff --git a/... b/...` file boundary
        git_match = _DIFF_GIT_RE.match(line)
        if git_match:
            flush_file()
            in_file = True
            old_path = git_match.group(1) or git_match.group(2)
            new_path = git_match.group(3) or git_match.group(4)
            idx += 1
            continue

        # Plain unified diff boundary without `diff --git`
        if (
            line.startswith("--- ")
            and cur_hunk_meta is None
            and idx + 1 < total
            and lines[idx + 1].startswith("+++ ")
        ):
            if not in_file:
                in_file = True
            elif hunks or is_binary:
                flush_file()
                in_file = True
            parsed_old = _clean_diff_path(line[4:])
            parsed_new = _clean_diff_path(lines[idx + 1][4:])
            if parsed_old is None:
                old_path = None
                status = status or "added"
            else:
                old_path = parsed_old
            if parsed_new is None:
                new_path = None
                status = status or "deleted"
            else:
                new_path = parsed_new
            idx += 2
            continue

        if not in_file:
            idx += 1
            continue

        # File-level metadata lines before/between hunks
        if cur_hunk_meta is None:
            if line.startswith("new file mode"):
                status = "added"
                old_path = None
                idx += 1
                continue
            if line.startswith("deleted file mode"):
                status = "deleted"
                new_path = None
                idx += 1
                continue
            if line.startswith("rename from "):
                status = "renamed"
                old_path = line[len("rename from ") :].strip()
                idx += 1
                continue
            if line.startswith("rename to "):
                status = "renamed"
                new_path = line[len("rename to ") :].strip()
                idx += 1
                continue
            if line.startswith("Binary files ") or line.startswith("GIT binary patch"):
                is_binary = True
                idx += 1
                continue
            if line.startswith(
                (
                    "index ",
                    "old mode ",
                    "new mode ",
                    "similarity index ",
                    "dissimilarity index ",
                    "copy from ",
                    "copy to ",
                )
            ):
                idx += 1
                continue

        # Hunk header
        hunk_match = _HUNK_HEADER_RE.match(line)
        if hunk_match:
            flush_hunk()
            old_start = int(hunk_match.group(1))
            old_count = int(hunk_match.group(2)) if hunk_match.group(2) is not None else 1
            new_start = int(hunk_match.group(3))
            new_count = int(hunk_match.group(4)) if hunk_match.group(4) is not None else 1
            header_ctx = hunk_match.group(5) or ""
            cur_hunk_meta = (old_start, old_count, new_start, new_count, header_ctx)
            idx += 1
            continue

        # Inside hunk body
        if cur_hunk_meta is not None:
            if line.startswith("+") and not line.startswith("+++ "):
                cur_added.append(line[1:])
            elif line.startswith("-") and not line.startswith("--- "):
                cur_removed.append(line[1:])
            elif line.startswith(" "):
                cur_context.append(line[1:])
            elif line.startswith("\\ No newline at end of file"):
                pass
            else:
                # Non-hunk line terminates current hunk
                flush_hunk()
                continue

        idx += 1

    flush_file()
    return ParsedDiff(files=tuple(files))
