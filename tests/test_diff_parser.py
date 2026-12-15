"""Tests for unified diff parsing."""

from __future__ import annotations

from commit_craft.diff_parser import parse_unified_diff


def test_parse_empty_and_whitespace_diff() -> None:
    assert parse_unified_diff("").is_empty
    assert parse_unified_diff("   \n\n  ").is_empty


def test_parse_modified_added_deleted_renamed_and_binary() -> None:
    diff_text = """diff --git a/src/app/auth.py b/src/app/auth.py
index 1111111..2222222 100644
--- a/src/app/auth.py
+++ b/src/app/auth.py
@@ -10,3 +10,5 @@ def verify_token(token: str) -> bool:
     if not token:
         return False
+    if len(token) < 8:
+        return False
     return True
diff --git a/src/app/new_mod.py b/src/app/new_mod.py
new file mode 100644
index 0000000..3333333
--- /dev/null
+++ b/src/app/new_mod.py
@@ -0,0 +1,2 @@
+def hello() -> str:
+    return "hi"
diff --git a/src/app/old_mod.py b/src/app/old_mod.py
deleted file mode 100644
index 4444444..0000000
--- a/src/app/old_mod.py
+++ /dev/null
@@ -1,2 +0,0 @@
-def legacy() -> None:
-    pass
diff --git a/src/app/a.py b/src/app/b.py
similarity index 90%
rename from src/app/a.py
rename to src/app/b.py
diff --git a/assets/logo.png b/assets/logo.png
index 5555555..6666666 100644
Binary files a/assets/logo.png and b/assets/logo.png differ
"""
    parsed = parse_unified_diff(diff_text)
    assert len(parsed.files) == 5

    f_mod, f_add, f_del, f_ren, f_bin = parsed.files
    assert f_mod.status == "modified"
    assert f_mod.path == "src/app/auth.py"
    assert f_mod.additions == 2
    assert f_mod.deletions == 0
    assert f_mod.hunks[0].header_context == "def verify_token(token: str) -> bool:"

    assert f_add.status == "added"
    assert f_add.old_path is None
    assert f_add.new_path == "src/app/new_mod.py"
    assert f_add.additions == 2

    assert f_del.status == "deleted"
    assert f_del.old_path == "src/app/old_mod.py"
    assert f_del.new_path is None
    assert f_del.deletions == 2

    assert f_ren.status == "renamed"
    assert f_ren.old_path == "src/app/a.py"
    assert f_ren.new_path == "src/app/b.py"

    assert f_bin.is_binary is True
    assert f_bin.path == "assets/logo.png"


def test_parse_plain_unified_diff_without_git_header() -> None:
    diff_text = """--- a/docs/guide.md
+++ b/docs/guide.md
@@ -1,2 +1,3 @@
 # Guide
-Old line
+New line
+Extra line
"""
    parsed = parse_unified_diff(diff_text)
    assert len(parsed.files) == 1
    assert parsed.files[0].path == "docs/guide.md"
    assert parsed.files[0].additions == 2
    assert parsed.files[0].deletions == 1


def test_parse_quoted_paths_with_spaces() -> None:
    diff_text = """diff --git "a/docs/my guide.md" "b/docs/my guide.md"
--- "a/docs/my guide.md"
+++ "b/docs/my guide.md"
@@ -1 +1 @@
-old
+new
"""
    parsed = parse_unified_diff(diff_text)
    assert len(parsed.files) == 1
    assert parsed.files[0].path == "docs/my guide.md"
