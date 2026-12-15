"""Git hook installer and uninstaller for `commit-msg` and `prepare-commit-msg`."""

from __future__ import annotations

import os
import stat
import sys
from dataclasses import dataclass
from pathlib import Path

from .git_utils import get_hooks_dir

MANAGED_MARKER = "# managed-by: commit-craft"


@dataclass(frozen=True)
class HookInstallResult:
    """Result of installing or uninstalling a git hook."""

    hook_name: str
    hook_path: Path
    action: str  # installed, updated, uninstalled, dry_run, skipped
    script: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "hook_name": self.hook_name,
            "hook_path": str(self.hook_path),
            "action": self.action,
        }


def _sh_quote(value: str) -> str:
    return "'" + value.replace("'", "'\"'\"'") + "'"


def build_commit_msg_hook(
    *,
    max_length: int = 72,
    allow_merge: bool = True,
    python_executable: str | None = None,
) -> str:
    """Build a portable POSIX sh `commit-msg` hook script."""
    py_exec = python_executable or sys.executable
    extra_flags = f"--max-length {int(max_length)}"
    if not allow_merge:
        extra_flags += " --no-allow-merge"

    return (
        "#!/bin/sh\n"
        f"{MANAGED_MARKER}\n"
        "set -eu\n\n"
        'MSG_FILE="$1"\n'
        "if command -v commit-craft >/dev/null 2>&1; then\n"
        f'  exec commit-craft lint {extra_flags} "$MSG_FILE"\n'
        f"elif [ -x {_sh_quote(py_exec)} ]; then\n"
        f'  exec {_sh_quote(py_exec)} -m commit_craft lint {extra_flags} "$MSG_FILE"\n'
        "elif command -v python3 >/dev/null 2>&1; then\n"
        f'  exec python3 -m commit_craft lint {extra_flags} "$MSG_FILE"\n'
        "else\n"
        '  echo "commit-craft hook error: neither commit-craft nor python3 found on PATH." >&2\n'
        "  exit 1\n"
        "fi\n"
    )


def build_prepare_commit_msg_hook(
    *,
    max_length: int = 72,
    python_executable: str | None = None,
) -> str:
    """Build a portable POSIX sh `prepare-commit-msg` hook script."""
    py_exec = python_executable or sys.executable
    return (
        "#!/bin/sh\n"
        f"{MANAGED_MARKER}\n"
        "set -eu\n\n"
        'MSG_FILE="$1"\n'
        'COMMIT_SOURCE="${2:-}"\n'
        "# Only auto-populate when no explicit message/merge/squash source was given\n"
        'if [ -n "$COMMIT_SOURCE" ]; then\n'
        "  exit 0\n"
        "fi\n\n"
        "if command -v commit-craft >/dev/null 2>&1; then\n"
        f"  DRAFT=$(commit-craft generate --max-length {int(max_length)} || true)\n"
        f"elif [ -x {_sh_quote(py_exec)} ]; then\n"
        f"  DRAFT=$({_sh_quote(py_exec)} -m commit_craft generate --max-length {int(max_length)} || true)\n"
        "elif command -v python3 >/dev/null 2>&1; then\n"
        f"  DRAFT=$(python3 -m commit_craft generate --max-length {int(max_length)} || true)\n"
        "else\n"
        "  exit 0\n"
        "fi\n\n"
        'if [ -n "$DRAFT" ]; then\n'
        '  EXISTING=$(cat "$MSG_FILE" 2>/dev/null || true)\n'
        '  printf "%s\\n\\n%s\\n" "$DRAFT" "$EXISTING" > "$MSG_FILE"\n'
        "fi\n"
    )


def _is_managed_hook(path: Path) -> bool:
    if not path.exists():
        return False
    try:
        return MANAGED_MARKER in path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False


def install_git_hook(
    *,
    hook_name: str = "commit-msg",
    repo_path: Path | str | None = None,
    max_length: int = 72,
    allow_merge: bool = True,
    force: bool = False,
    dry_run: bool = False,
) -> HookInstallResult:
    """Install a managed git hook into the repository's hooks directory."""
    if hook_name not in ("commit-msg", "prepare-commit-msg"):
        raise ValueError(
            f"Unsupported hook `{hook_name}`. Expected `commit-msg` or `prepare-commit-msg`."
        )

    hooks_dir = get_hooks_dir(repo_path)
    hook_path = hooks_dir / hook_name

    if hook_name == "commit-msg":
        script = build_commit_msg_hook(max_length=max_length, allow_merge=allow_merge)
    else:
        script = build_prepare_commit_msg_hook(max_length=max_length)

    existed = hook_path.exists()
    if existed and not _is_managed_hook(hook_path) and not force:
        raise FileExistsError(
            f"Hook `{hook_path}` already exists and is not managed by commit-craft. "
            "Pass `--force` to overwrite it."
        )

    if dry_run:
        return HookInstallResult(
            hook_name=hook_name,
            hook_path=hook_path,
            action="dry_run",
            script=script,
        )

    hooks_dir.mkdir(parents=True, exist_ok=True)
    hook_path.write_text(script, encoding="utf-8", newline="\n")

    try:
        mode = hook_path.stat().st_mode
        hook_path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    except OSError:
        # Windows filesystems may ignore POSIX chmod bits
        pass

    return HookInstallResult(
        hook_name=hook_name,
        hook_path=hook_path,
        action="updated" if existed else "installed",
        script=script,
    )


def uninstall_git_hook(
    *,
    hook_name: str = "commit-msg",
    repo_path: Path | str | None = None,
    force: bool = False,
) -> HookInstallResult:
    """Remove a managed git hook from the repository's hooks directory."""
    hooks_dir = get_hooks_dir(repo_path)
    hook_path = hooks_dir / hook_name

    if not hook_path.exists():
        return HookInstallResult(
            hook_name=hook_name,
            hook_path=hook_path,
            action="skipped",
        )

    if not _is_managed_hook(hook_path) and not force:
        raise PermissionError(
            f"Hook `{hook_path}` is not managed by commit-craft. Pass `--force` to remove it."
        )

    os.unlink(hook_path)
    return HookInstallResult(
        hook_name=hook_name,
        hook_path=hook_path,
        action="uninstalled",
    )
