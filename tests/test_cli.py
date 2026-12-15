"""End-to-end CLI tests covering subcommands, JSON output, and exit codes."""

from __future__ import annotations

import io
import json
import subprocess
from pathlib import Path

import pytest

from commit_craft.cli import main

_DIFF_SNIPPET = """diff --git a/src/commit_craft/validator.py b/src/commit_craft/validator.py
new file mode 100644
--- /dev/null
+++ b/src/commit_craft/validator.py
@@ -0,0 +1,4 @@
+def validate_scope(scope: str) -> bool:
+    return bool(scope)
"""


def test_cli_generate_from_stdin_and_json(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO(_DIFF_SNIPPET))
    code = main(["generate", "--stdin", "--json"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["change_type"] == "feat"
    assert payload["scope"] == "validator"
    assert payload["header"].startswith("feat(validator): ")


def test_cli_generate_empty_stdin_returns_1(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    code = main(["generate", "--stdin"])
    assert code == 1
    assert "no diff content" in capsys.readouterr().err


def test_cli_analyze_from_diff_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    diff_file = tmp_path / "sample.diff"
    diff_file.write_text(_DIFF_SNIPPET, encoding="utf-8")

    code = main(["analyze", "--diff-file", str(diff_file), "--json"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["change_type"] == "feat"
    assert payload["symbol_changes"]["added_functions"] == ["validate_scope"]


def test_cli_lint_valid_invalid_and_missing_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["lint", "-m", "fix(parser): handle empty hunks"]) == 0
    assert "ok:" in capsys.readouterr().out

    assert main(["lint", "-m", "Fixed bug.", "--json"]) == 1
    bad_payload = json.loads(capsys.readouterr().out)
    assert bad_payload["valid"] is False
    codes = {i["code"] for i in bad_payload["issues"]}
    assert "CC002" in codes

    msg_file = tmp_path / "COMMIT_EDITMSG"
    msg_file.write_text("docs: update installation guide\n# comment\n", encoding="utf-8")
    assert main(["lint", str(msg_file)]) == 0
    capsys.readouterr()

    assert main(["lint", str(tmp_path / "does_not_exist")]) == 2
    assert "not found" in capsys.readouterr().err


def test_cli_install_hook_dry_run(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo = tmp_path / "r"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=str(repo), check=True, capture_output=True)

    code = main(["install-hook", "--repo", str(repo), "--all-hooks", "--dry-run", "--json"])
    assert code == 0
    items = json.loads(capsys.readouterr().out)
    assert len(items) == 2
    assert {item["hook_name"] for item in items} == {"commit-msg", "prepare-commit-msg"}
    assert all(item["action"] == "dry_run" for item in items)
