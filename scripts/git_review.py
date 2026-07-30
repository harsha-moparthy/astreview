"""Review a real git PR range: `python scripts/git_review.py REPO BASE HEAD [--provider P]`.

Materializes old/new contents of changed .py files straight from git objects
(no checkout needed) and runs the full pipeline.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from astreview.llm import get_provider  # noqa: E402
from astreview.review import render_markdown, review_files  # noqa: E402


def _git(repo: str, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", repo, *args], capture_output=True, text=True, check=False
    )
    if result.returncode != 0 and "does not exist" not in result.stderr:
        result.check_returncode()
    return result.stdout


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo")
    parser.add_argument("base")
    parser.add_argument("head")
    parser.add_argument("--provider", default="heuristic")
    args = parser.parse_args()

    changed = _git(
        args.repo, "diff", "--name-only", f"{args.base}..{args.head}", "--", "*.py"
    ).splitlines()
    if not changed:
        print("no Python files changed in range")
        return 0

    pairs: dict[str, tuple[str, str]] = {}
    for path in changed:
        old = _git(args.repo, "show", f"{args.base}:{path}") if path else ""
        new = _git(args.repo, "show", f"{args.head}:{path}") if path else ""
        pairs[path] = (old, new)

    result = review_files(pairs, get_provider(args.provider))
    print(render_markdown(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
