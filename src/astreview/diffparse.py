"""Unified-diff parsing and generation.

Handles the subset of `git diff` / `difflib.unified_diff` output the bot
consumes: per-file headers, hunk headers, and hunk bodies. Anything else
(binary files, mode changes) is skipped rather than guessed at.
"""

from __future__ import annotations

import difflib
import re

from .model import FileDiff, Hunk

_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def parse_unified_diff(text: str) -> list[FileDiff]:
    """Parse unified diff text into FileDiff objects."""
    files: list[FileDiff] = []
    path: str | None = None
    is_new = False
    is_deleted = False
    hunks: list[Hunk] = []
    cur_header: tuple[int, int, int, int] | None = None
    cur_lines: list[str] = []

    def flush_hunk() -> None:
        nonlocal cur_header, cur_lines
        if cur_header is not None:
            hunks.append(Hunk(*cur_header, lines=tuple(cur_lines)))
        cur_header = None
        cur_lines = []

    def flush_file() -> None:
        nonlocal path, hunks, is_new, is_deleted
        flush_hunk()
        if path is not None and hunks:
            files.append(
                FileDiff(
                    path=path,
                    hunks=tuple(hunks),
                    is_new_file=is_new,
                    is_deleted_file=is_deleted,
                )
            )
        path = None
        hunks = []
        is_new = is_deleted = False

    for line in text.splitlines():
        if line.startswith("diff --git"):
            flush_file()
            continue
        if line.startswith("new file mode"):
            is_new = True
            continue
        if line.startswith("deleted file mode"):
            is_deleted = True
            continue
        if line.startswith("--- "):
            flush_hunk()
            continue
        if line.startswith("+++ "):
            target = line[4:].split("\t")[0].strip()
            if target != "/dev/null":
                path = target.removeprefix("b/")
            continue
        m = _HUNK_RE.match(line)
        if m:
            flush_hunk()
            old_start = int(m.group(1))
            old_count = int(m.group(2) or "1")
            new_start = int(m.group(3))
            new_count = int(m.group(4) or "1")
            cur_header = (old_start, old_count, new_start, new_count)
            continue
        if cur_header is not None and (line[:1] in {" ", "+", "-"} or line == ""):
            cur_lines.append(line if line else " ")
            continue

    flush_file()
    return files


def diff_file_pair(path: str, old: str, new: str, context: int = 3) -> FileDiff | None:
    """Build a FileDiff for one file's old/new contents. None when identical."""
    old_lines = old.splitlines(keepends=True)
    new_lines = new.splitlines(keepends=True)
    raw = list(
        difflib.unified_diff(
            old_lines, new_lines, fromfile=f"a/{path}", tofile=f"b/{path}", n=context
        )
    )
    if not raw:
        return None
    parsed = parse_unified_diff("".join(raw))
    if not parsed:
        return None
    fd = parsed[0]
    return FileDiff(
        path=path,
        hunks=fd.hunks,
        is_new_file=not old,
        is_deleted_file=not new,
    )


def render_unified_diff(path: str, old: str, new: str, context: int = 3) -> str:
    """Unified diff text for a file pair (used by the naive baseline)."""
    old_lines = old.splitlines(keepends=True)
    new_lines = new.splitlines(keepends=True)
    return "".join(
        difflib.unified_diff(
            old_lines, new_lines, fromfile=f"a/{path}", tofile=f"b/{path}", n=context
        )
    )
