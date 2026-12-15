"""Safe subprocess wrappers for reading git diffs, blobs, and hook paths."""

from __future__ import annotations

import subprocess
from pathlib import Path

from .analyzer import ContentProvider


class GitError(RuntimeError):
    """Raised when a git subprocess invocation fails."""


def _run_git(
    args: list[str],
    *,
    cwd: Path | str | None = None,
    input_text: str | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    cmd = ["git", *args]
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd is not None else None,
            input=input_text,
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            check=False,
        )
    except FileNotFoundError as exc:
        raise GitError("`git` executable was not found on PATH.") from exc

    if check and proc.returncode != 0:
        err = proc.stderr.strip() or proc.stdout.strip() or f"exit code {proc.returncode}"
        raise GitError(f"git {' '.join(args)} failed: {err}")
    return proc


def get_repo_root(cwd: Path | str | None = None) -> Path:
    """Return the absolute path to the git repository root."""
    proc = _run_git(["rev-parse", "--show-toplevel"], cwd=cwd)
    return Path(proc.stdout.strip()).resolve()


def get_hooks_dir(cwd: Path | str | None = None) -> Path:
    """Return the active git hooks directory (respects `core.hooksPath`)."""
    base = Path(cwd).resolve() if cwd is not None else Path.cwd()
    proc = _run_git(["rev-parse", "--git-path", "hooks"], cwd=base)
    raw = Path(proc.stdout.strip())
    if raw.is_absolute():
        return raw
    return (base / raw).resolve()


def get_staged_diff(cwd: Path | str | None = None) -> str:
    """Return the unified diff for staged changes (`git diff --cached`)."""
    proc = _run_git(
        ["diff", "--cached", "--no-color", "--no-ext-diff", "--unified=3"],
        cwd=cwd,
    )
    return proc.stdout


def get_rev_diff(rev_range: str, cwd: Path | str | None = None) -> str:
    """Return the unified diff for a git revision or revision range."""
    proc = _run_git(
        ["diff", "--no-color", "--no-ext-diff", "--unified=3", rev_range],
        cwd=cwd,
    )
    return proc.stdout


def get_git_blob(spec: str, cwd: Path | str | None = None) -> str | None:
    """Return UTF-8 text of a git object spec (e.g. `HEAD:path` or `:path`), or None if absent."""
    proc = _run_git(["show", spec], cwd=cwd, check=False)
    if proc.returncode != 0:
        return None
    return proc.stdout


def make_staged_content_provider(cwd: Path | str | None = None) -> ContentProvider:
    """Create a provider returning `(HEAD_source, index_source)` for staged files."""
    repo_root = get_repo_root(cwd)

    def _provider(rel_path: str) -> tuple[str | None, str | None]:
        posix_path = rel_path.replace("\\", "/")
        before = get_git_blob(f"HEAD:{posix_path}", cwd=repo_root)
        after = get_git_blob(f":{posix_path}", cwd=repo_root)
        return before, after

    return _provider


def make_rev_content_provider(
    rev_range: str, cwd: Path | str | None = None
) -> ContentProvider | None:
    """Create a provider for `base..head` or `base...head` revision ranges."""
    if "..." in rev_range:
        left, right = rev_range.split("...", 1)
    elif ".." in rev_range:
        left, right = rev_range.split("..", 1)
    else:
        return None

    left = left.strip() or "HEAD"
    right = right.strip() or "HEAD"
    repo_root = get_repo_root(cwd)

    def _provider(rel_path: str) -> tuple[str | None, str | None]:
        posix_path = rel_path.replace("\\", "/")
        before = get_git_blob(f"{left}:{posix_path}", cwd=repo_root)
        after = get_git_blob(f"{right}:{posix_path}", cwd=repo_root)
        return before, after

    return _provider


def run_git_commit(message: str, cwd: Path | str | None = None) -> str:
    """Create a git commit using the provided message via stdin."""
    proc = _run_git(["commit", "-F", "-"], cwd=cwd, input_text=message)
    return proc.stdout.strip()
