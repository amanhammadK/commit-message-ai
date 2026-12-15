"""Tests for change classification, scope inference, and commit message generation."""

from __future__ import annotations

import pytest

from commit_craft.analyzer import analyze_diff
from commit_craft.generator import generate_commit_message
from commit_craft.linter import lint_commit_message


@pytest.mark.parametrize(
    ("diff_text", "expected_type", "expected_scope"),
    [
        (
            """diff --git a/README.md b/README.md
--- a/README.md
+++ b/README.md
@@ -1,2 +1,4 @@
 # Project
+Added usage examples.
""",
            "docs",
            None,
        ),
        (
            """diff --git a/tests/test_parser.py b/tests/test_parser.py
new file mode 100644
--- /dev/null
+++ b/tests/test_parser.py
@@ -0,0 +1,3 @@
+def test_empty():
+    assert True
""",
            "test",
            "parser",
        ),
        (
            """diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml
--- a/.github/workflows/ci.yml
+++ b/.github/workflows/ci.yml
@@ -10,1 +10,2 @@
       - run: pytest
+      - run: ruff check src tests
""",
            "ci",
            None,
        ),
        (
            """diff --git a/pyproject.toml b/pyproject.toml
--- a/pyproject.toml
+++ b/pyproject.toml
@@ -1,3 +1,4 @@
 [project]
 name = "demo"
+version = "0.2.0"
""",
            "build",
            "pyproject",
        ),
        (
            """diff --git a/.gitignore b/.gitignore
--- a/.gitignore
+++ b/.gitignore
@@ -1,2 +1,3 @@
 __pycache__/
+.mypy_cache/
""",
            "chore",
            "gitignore",
        ),
    ],
)
def test_non_code_classification_and_self_linting(
    diff_text: str, expected_type: str, expected_scope: str | None
) -> None:
    proposal = generate_commit_message(diff_text)
    assert proposal.change_type == expected_type
    assert proposal.scope == expected_scope
    lint = lint_commit_message(proposal.message, allow_merge=False)
    assert lint.valid, f"Generated message failed lint: {proposal.message} -> {lint.issues}"


def test_feat_new_module_and_public_symbols() -> None:
    diff_text = """diff --git a/src/commit_craft/cache.py b/src/commit_craft/cache.py
new file mode 100644
--- /dev/null
+++ b/src/commit_craft/cache.py
@@ -0,0 +1,8 @@
+class DiffCache:
+    def get(self, key: str) -> str | None:
+        return None
+
+def build_cache_key(text: str) -> str:
+    return str(hash(text))
"""
    proposal = generate_commit_message(diff_text)
    assert proposal.change_type == "feat"
    assert proposal.scope == "cache"
    assert not proposal.breaking
    assert "DiffCache" in proposal.header
    assert lint_commit_message(proposal.message, allow_merge=False).valid


def test_fix_defensive_guard_with_regression_test() -> None:
    diff_text = """diff --git a/src/pkg/parser.py b/src/pkg/parser.py
--- a/src/pkg/parser.py
+++ b/src/pkg/parser.py
@@ -12,4 +12,8 @@ def parse_header(line: str) -> str:
+    if line is None or len(line) == 0:
+        raise ValueError("header cannot be empty")
     return line.strip()
diff --git a/tests/test_parser.py b/tests/test_parser.py
--- a/tests/test_parser.py
+++ b/tests/test_parser.py
@@ -1,2 +1,5 @@
+def test_parse_header_empty():
+    assert True
"""
    proposal = generate_commit_message(diff_text)
    assert proposal.change_type == "fix"
    assert proposal.scope == "parser"
    assert lint_commit_message(proposal.message, allow_merge=False).valid


def test_perf_optimization_detection() -> None:
    diff_text = """diff --git a/src/pkg/matcher.py b/src/pkg/matcher.py
--- a/src/pkg/matcher.py
+++ b/src/pkg/matcher.py
@@ -1,5 +1,8 @@ def match_pattern(text: str) -> bool:
+from functools import lru_cache
+
+@lru_cache(maxsize=256)
 def match_pattern(text: str) -> bool:
+    pattern = re.compile(r"^[a-z]+$")
     return bool(pattern.match(text))
"""
    analysis = analyze_diff(diff_text)
    assert analysis.change_type == "perf"
    assert analysis.scope == "matcher"
    proposal = generate_commit_message(diff_text)
    assert lint_commit_message(proposal.message, allow_merge=False).valid


def test_breaking_change_generates_bang_and_footer() -> None:
    diff_text = """diff --git a/src/pkg/client.py b/src/pkg/client.py
--- a/src/pkg/client.py
+++ b/src/pkg/client.py
@@ -1,8 +1,2 @@
-def fetch_v1(url: str) -> str:
-    return url
-
 def fetch_v2(url: str) -> str:
     return url
"""
    proposal = generate_commit_message(diff_text)
    assert proposal.breaking is True
    assert "!:" in proposal.header
    assert "BREAKING CHANGE:" in proposal.message
    assert "fetch_v1" in proposal.message
    assert lint_commit_message(proposal.message, allow_merge=False).valid


def test_subject_respects_custom_max_length_and_overrides() -> None:
    diff_text = """diff --git a/src/pkg/very_long_subsystem_name.py b/src/pkg/very_long_subsystem_name.py
new file mode 100644
--- /dev/null
+++ b/src/pkg/very_long_subsystem_name.py
@@ -0,0 +1,4 @@
+class ExtremelyDescriptiveConfigurationManagerFactory:
+    pass
"""
    proposal = generate_commit_message(
        diff_text,
        type_override="feat",
        scope_override="config",
        max_length=50,
    )
    assert len(proposal.header) <= 50
    assert proposal.header.startswith("feat(config): ")
    assert lint_commit_message(proposal.message, max_length=50, allow_merge=False).valid
