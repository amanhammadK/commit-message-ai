"""Tests for Python AST diffing and breaking-change detection."""

from __future__ import annotations

from commit_craft.ast_analyzer import analyze_python_ast_pair, analyze_python_diff_file
from commit_craft.diff_parser import parse_unified_diff


def test_ast_pair_detects_removed_function_class_method_and_cli_flag() -> None:
    before = """
import argparse

__all__ = ["keep_me", "old_fn", "LegacyClient"]

def keep_me(x: int) -> int:
    return x

def old_fn(a: int) -> int:
    return a + 1

def _private_helper() -> None:
    pass

class LegacyClient:
    pass

class Service:
    def run(self, mode: str = "fast") -> None:
        pass

    def deprecated_step(self) -> None:
        pass

def build_cli() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser()
    p.add_argument("--legacy-flag", action="store_true")
    p.add_argument("--verbose", "-v", action="store_true")
    return p
"""
    after = """
import argparse

__all__ = ["keep_me"]

def keep_me(x: int, required_extra: str) -> int:
    return x

class Service:
    def run(self, mode: str = "fast") -> None:
        pass

def build_cli() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser()
    p.add_argument("--verbose", "-v", action="store_true")
    p.add_argument("--json", action="store_true")
    return p
"""
    changes = analyze_python_ast_pair("src/pkg/api.py", before, after)
    assert changes is not None
    assert "old_fn" in changes.removed_functions
    assert "_private_helper" not in changes.removed_functions
    assert "LegacyClient" in changes.removed_classes
    assert "--legacy-flag" in changes.removed_cli_flags
    assert "--json" in changes.added_cli_flags

    kinds_and_symbols = {(b.kind, b.symbol) for b in changes.breaking_changes}
    assert ("removed_function", "old_fn") in kinds_and_symbols
    assert ("removed_class", "LegacyClient") in kinds_and_symbols
    assert ("removed_method", "Service.deprecated_step") in kinds_and_symbols
    assert ("signature_changed", "keep_me") in kinds_and_symbols
    assert ("removed_cli_flag", "--legacy-flag") in kinds_and_symbols


def test_ast_pair_non_breaking_additions_and_private_removals() -> None:
    before = """
def _internal_v1() -> int:
    return 1

def process(data: str) -> str:
    return data
"""
    after = """
def process(data: str, strict: bool = False) -> str:
    return data.strip() if strict else data

def format_output(text: str) -> str:
    return text
"""
    changes = analyze_python_ast_pair("src/pkg/core.py", before, after)
    assert changes is not None
    assert changes.breaking_changes == ()
    assert changes.added_functions == ("format_output",)
    assert changes.modified_functions == ("process",)


def test_ast_pair_handles_syntax_error_gracefully() -> None:
    assert analyze_python_ast_pair("broken.py", "def bad(:", "def ok(): pass") is None


def test_diff_fallback_detects_breaking_removals_without_git_blobs() -> None:
    diff_text = """diff --git a/src/tool/cli.py b/src/tool/cli.py
--- a/src/tool/cli.py
+++ b/src/tool/cli.py
@@ -1,10 +1,4 @@
-def legacy_export(path: str) -> None:
-    pass
-
-class OldRunner:
-    pass
-
 def build_parser(parser):
-    parser.add_argument("--old-mode", action="store_true")
+    parser.add_argument("--new-mode", action="store_true")
"""
    parsed = parse_unified_diff(diff_text)
    sym = analyze_python_diff_file(parsed.files[0])
    assert sym.removed_functions == ("legacy_export",)
    assert sym.removed_classes == ("OldRunner",)
    assert sym.removed_cli_flags == ("--old-mode",)
    assert sym.added_cli_flags == ("--new-mode",)
    assert len(sym.breaking_changes) == 3
