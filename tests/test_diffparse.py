from astreview.diffparse import diff_file_pair, parse_unified_diff

GIT_DIFF = """\
diff --git a/svc/util.py b/svc/util.py
index 1111111..2222222 100644
--- a/svc/util.py
+++ b/svc/util.py
@@ -1,4 +1,5 @@
 def f(x):
-    return x
+    y = x + 1
+    return y
\x20
 VALUE = 1
"""


def test_parse_git_diff_paths_and_hunks():
    files = parse_unified_diff(GIT_DIFF)
    assert len(files) == 1
    fd = files[0]
    assert fd.path == "svc/util.py"
    assert len(fd.hunks) == 1
    hunk = fd.hunks[0]
    assert (hunk.old_start, hunk.old_count, hunk.new_start, hunk.new_count) == (1, 4, 1, 5)


def test_added_and_removed_line_numbers():
    fd = parse_unified_diff(GIT_DIFF)[0]
    hunk = fd.hunks[0]
    assert hunk.added_lines == [2, 3]
    assert hunk.removed_lines == [2]


def test_diff_file_pair_roundtrip():
    old = "def f(x):\n    return x\n"
    new = "def f(x):\n    y = x + 1\n    return y\n"
    fd = diff_file_pair("svc/util.py", old, new)
    assert fd is not None
    assert fd.path == "svc/util.py"
    assert fd.added_lines == [2, 3]


def test_identical_files_yield_none():
    src = "def f():\n    return 1\n"
    assert diff_file_pair("a.py", src, src) is None


def test_new_file_detected():
    fd = diff_file_pair("a.py", "", "x = 1\n")
    assert fd is not None
    assert fd.is_new_file
