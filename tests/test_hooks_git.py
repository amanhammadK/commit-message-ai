"""Integration tests with a real temporary git repository and git hook installation."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from commit_craft.generator import generate_commit_message
from commit_craft.git_utils import get_staged_diff, make_staged_content_provider
from commit_craft.hooks import MANAGED_MARKER, install_git_hook, uninstall_git_hook
from commit_craft.linter import lint_commit_message


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args],
        cwd=str(repo),
        check=True,
        capture_output=True,
        text=True,
    )


def _init_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "demo_repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "user.email", "test@example.com")
    return repo


def test_staged_ast_breaking_change_detection_in_real_git_repo(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    src_dir = repo / "src" / "demo"
    src_dir.mkdir(parents=True)
    api_file = src_dir / "api.py"
    api_file.write_text(
        "def stable_fn(x: int) -> int:\n    return x\n\ndef old_api(y: int) -> int:\n    return y\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "feat(api): add initial api")

    # Remove old_api and stage the change
    api_file.write_text(
        "def stable_fn(x: int, z: str) -> int:\n    return x\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")

    diff_text = get_staged_diff(cwd=repo)
    provider = make_staged_content_provider(cwd=repo)
    proposal = generate_commit_message(diff_text, content_provider=provider)

    assert proposal.breaking is True
    assert "!:" in proposal.header
    assert "old_api" in proposal.message
    assert "stable_fn" in proposal.message
    assert "BREAKING CHANGE:" in proposal.message
    assert lint_commit_message(proposal.message, allow_merge=False).valid


def test_install_update_protect_and_uninstall_git_hooks(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)

    # Install commit-msg hook
    res1 = install_git_hook(hook_name="commit-msg", repo_path=repo, max_length=65)
    assert res1.action == "installed"
    assert res1.hook_path.exists()
    content = res1.hook_path.read_text(encoding="utf-8")
    assert MANAGED_MARKER in content
    assert "--max-length 65" in content

    # Idempotent update
    res2 = install_git_hook(hook_name="commit-msg", repo_path=repo, max_length=72)
    assert res2.action == "updated"

    # Uninstall managed hook
    res3 = uninstall_git_hook(hook_name="commit-msg", repo_path=repo)
    assert res3.action == "uninstalled"
    assert not res1.hook_path.exists()

    # Protect foreign existing hook unless --force
    foreign = res1.hook_path
    foreign.write_text("#!/bin/sh\necho custom hook\n", encoding="utf-8")
    with pytest.raises(FileExistsError):
        install_git_hook(hook_name="commit-msg", repo_path=repo, force=False)
    with pytest.raises(PermissionError):
        uninstall_git_hook(hook_name="commit-msg", repo_path=repo, force=False)

    # Overwrite with --force
    res4 = install_git_hook(hook_name="commit-msg", repo_path=repo, force=True)
    assert res4.action == "updated"
    assert MANAGED_MARKER in foreign.read_text(encoding="utf-8")
