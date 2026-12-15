"""Tests for Conventional Commits 1.0.0 linter."""

from __future__ import annotations

import pytest

from commit_craft.linter import lint_commit_message


@pytest.mark.parametrize(
    "msg",
    [
        "feat(parser): add unified diff hunk parser",
        "fix: handle empty stdin without crashing",
        "refactor(api)!: drop legacy endpoint\n\nBREAKING CHANGE: Removed `/v1/items`.",
        "perf(cache): speed up lookup table",
        "chore: process pending queue items",
        "fix(net): address timeout edge case",
        "feat(cli): embed default config template",
        "feat(cli): add CLI flags for JSON output",
        "docs: update README examples\n\n# git comment line\n# ------------------------ >8 ------------------------\n# ignored diff below\n+broken line",
    ],
)
def test_valid_commit_messages(msg: str) -> None:
    res = lint_commit_message(msg, allow_merge=False)
    assert res.valid, f"Expected valid for {msg!r}, got issues: {res.issues}"


def test_empty_and_comment_only_message_fails_cc001() -> None:
    res = lint_commit_message("# Only git comments\n# Another line\n")
    assert not res.valid
    assert any(i.code == "CC001" for i in res.errors)


def test_invalid_header_and_unknown_type() -> None:
    res_bad = lint_commit_message("Updated the parser")
    assert not res_bad.valid
    assert any(i.code == "CC002" for i in res_bad.errors)

    res_type = lint_commit_message("feature(auth): add login")
    assert not res_type.valid
    assert any(i.code == "CC003" for i in res_type.errors)


def test_header_length_limit_cc004() -> None:
    long_msg = "feat(analyzer): " + "a" * 65
    res = lint_commit_message(long_msg, max_length=72)
    assert not res.valid
    assert any(i.code == "CC004" for i in res.errors)


def test_trailing_period_cc005() -> None:
    res = lint_commit_message("fix(parser): handle empty hunks.")
    assert not res.valid
    assert any(i.code == "CC005" for i in res.errors)


@pytest.mark.parametrize(
    "msg",
    [
        "feat(cli): added json output mode",
        "fix(parser): fixed crash on binary files",
        "refactor(core): simplifying scope inference",
        "chore: updates lockfile",
        "docs: documented installation steps",
    ],
)
def test_non_imperative_verbs_fail_cc006(msg: str) -> None:
    res = lint_commit_message(msg)
    assert not res.valid
    assert any(i.code == "CC006" for i in res.errors)


def test_missing_blank_line_before_body_cc008() -> None:
    res = lint_commit_message("feat(cli): add analyze command\nThis line has no blank separator")
    assert not res.valid
    assert any(i.code == "CC008" for i in res.errors)


def test_breaking_change_footer_validation_cc009() -> None:
    res_bad = lint_commit_message("refactor(api)!: drop v1\n\nbreaking change: removed v1")
    assert not res_bad.valid
    assert any(i.code == "CC009" for i in res_bad.errors)

    res_empty = lint_commit_message("refactor(api)!: drop v1\n\nBREAKING CHANGE:")
    assert not res_empty.valid
    assert any(i.code == "CC009" for i in res_empty.errors)


def test_merge_commit_skipped_by_default_and_enforced_when_disabled() -> None:
    msg = "Merge pull request #42 from user/feature-branch"
    assert lint_commit_message(msg, allow_merge=True).valid
    assert lint_commit_message(msg, allow_merge=True).skipped_reason is not None
    assert not lint_commit_message(msg, allow_merge=False).valid
