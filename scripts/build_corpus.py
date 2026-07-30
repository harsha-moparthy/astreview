"""Build the evaluation corpus under bench/corpus/.

Each case has old/new file contents. Bug labels are written inline in the new
sources as `# BUG:<category>` markers; this script strips the markers and
records the exact line numbers, so labels can never drift from the code.
Benign cases (renames, formatting, docstrings) have zero labels: anything
reported there is a false positive by definition.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

CORPUS = Path(__file__).resolve().parent.parent / "bench" / "corpus"
_MARKER = re.compile(r"\s*# BUG:(\w+)\s*$")


def _extract(files: dict[str, str]) -> tuple[dict[str, str], list[dict]]:
    clean: dict[str, str] = {}
    bugs: list[dict] = []
    for path, text in files.items():
        out_lines: list[str] = []
        for i, line in enumerate(text.splitlines(), start=1):
            m = _MARKER.search(line)
            if m:
                bugs.append({"path": path, "line": i, "category": m.group(1)})
                line = _MARKER.sub("", line)
            out_lines.append(line)
        clean[path] = "\n".join(out_lines) + "\n"
    return clean, bugs


def case(name: str, description: str, old: dict[str, str], new: dict[str, str]) -> None:
    clean_old, _ = _extract(old)
    clean_new, bugs = _extract(new)
    data = {
        "name": name,
        "description": description,
        "old_files": clean_old,
        "new_files": clean_new,
        "bugs": bugs,
    }
    CORPUS.mkdir(parents=True, exist_ok=True)
    (CORPUS / f"{name}.json").write_text(json.dumps(data, indent=2) + "\n")
    print(f"wrote {name}: {len(bugs)} bug label(s)")


def main() -> None:
    # 1. Mutable default argument introduced during a refactor.
    case(
        "01-mutable-default",
        "Refactor adds a cache parameter with a mutable default.",
        old={
            "svc/cache.py": '''\
def fetch(key):
    """Fetch a value for key."""
    return _backend_get(key)


def _backend_get(key):
    return {"key": key}
''',
        },
        new={
            "svc/cache.py": '''\
def fetch(key, cache={}):  # BUG:bug
    """Fetch a value for key, memoized."""
    if key not in cache:
        cache[key] = _backend_get(key)
    return cache[key]


def _backend_get(key):
    return {"key": key}
''',
        },
    )

    # 2. Error handling degraded: bare except plus swallowed exception.
    case(
        "02-swallowed-errors",
        "Error handling change swallows failures silently.",
        old={
            "svc/loader.py": '''\
import json


def load_config(path):
    with open(path) as fh:
        return json.load(fh)
''',
        },
        new={
            "svc/loader.py": '''\
import json


def load_config(path):
    try:
        with open(path) as fh:
            return json.load(fh)
    except:  # BUG:error_handling
        pass  # BUG:error_handling
    return {}
''',
        },
    )

    # 3. eval() on request data introduced.
    case(
        "03-eval-injection",
        "Handler starts eval-ing a filter expression from the request.",
        old={
            "svc/handler.py": '''\
def apply_filter(rows, expr):
    return [r for r in rows if r.get("status") == expr]
''',
        },
        new={
            "svc/handler.py": '''\
def apply_filter(rows, expr):
    predicate = eval("lambda r: " + expr)  # BUG:security
    return [r for r in rows if predicate(r)]
''',
        },
    )

    # 4. == None comparison and hard indexing added.
    case(
        "04-none-and-index",
        "New helper compares to None with == and hard-indexes a list.",
        old={
            "svc/util.py": '''\
def first_active(items):
    for item in items:
        if item.active:
            return item
    return None
''',
        },
        new={
            "svc/util.py": '''\
def first_active(items):
    active = [i for i in items if i.active]
    return active[0]  # BUG:bug


def is_unset(value):
    return value == None  # BUG:maintainability
''',
        },
    )

    # 5. subprocess with shell=True on a formatted string.
    case(
        "05-shell-injection",
        "Deploy step shells out with shell=True and interpolation.",
        old={
            "ops/deploy.py": '''\
import subprocess


def restart(service):
    subprocess.run(["systemctl", "restart", service], check=True)
''',
        },
        new={
            "ops/deploy.py": '''\
import subprocess


def restart(service):
    subprocess.run(f"systemctl restart {service}", shell=True, check=True)  # BUG:security
''',
        },
    )

    # 6. Average without an empty guard (division by len).
    case(
        "06-zero-division",
        "New aggregate divides by len() with no empty-input guard.",
        old={
            "svc/stats.py": '''\
def total(values):
    return sum(values)
''',
        },
        new={
            "svc/stats.py": '''\
def total(values):
    return sum(values)


def mean(values):
    return sum(values) / len(values)  # BUG:bug
''',
        },
    )

    # 7. Pure rename -- zero bugs; any finding is a false positive.
    # The unchanged context contains bait patterns a naive reviewer flags.
    case(
        "07-pure-rename",
        "Function renamed, body identical. Context has pre-existing smells.",
        old={
            "svc/report.py": '''\
import time


def poll_until_ready(job):
    while not job.done():
        time.sleep(1)
    return job.result()


def make_report(rows):
    lines = []
    for i in range(len(rows)):
        lines.append(str(rows[i]))
    return "\\n".join(lines)
''',
        },
        new={
            "svc/report.py": '''\
import time


def poll_until_ready(job):
    while not job.done():
        time.sleep(1)
    return job.result()


def build_report(rows):
    lines = []
    for i in range(len(rows)):
        lines.append(str(rows[i]))
    return "\\n".join(lines)
''',
        },
    )

    # 8. Formatting-only change -- zero bugs.
    case(
        "08-formatting-only",
        "Black-style reflow of an existing function; no semantic change.",
        old={
            "svc/query.py": '''\
def build_query(table, columns, where=None):
    cols = ", ".join(columns)
    sql = "SELECT " + cols + " FROM " + table
    if where is not None:
        sql = sql + " WHERE " + where
    return sql
''',
        },
        new={
            "svc/query.py": '''\
def build_query(table, columns, where=None):
    cols = ", ".join(columns)
    sql = (
        "SELECT "
        + cols
        + " FROM "
        + table
    )
    if where is not None:
        sql = sql + " WHERE " + where
    return sql
''',
        },
    )

    # 9. Docstring-only change -- zero bugs.
    case(
        "09-docstring-only",
        "Docstring rewritten; body untouched.",
        old={
            "svc/auth.py": '''\
def verify(token):
    """Check token."""
    parts = token.split(".")
    if len(parts) != 3:
        return False
    return _check_signature(parts)


def _check_signature(parts):
    return bool(parts[2])
''',
        },
        new={
            "svc/auth.py": '''\
def verify(token):
    """Verify a JWT-shaped token.

    Returns False for malformed tokens instead of raising, because callers
    treat verification failure as an auth denial, not an error.
    """
    parts = token.split(".")
    if len(parts) != 3:
        return False
    return _check_signature(parts)


def _check_signature(parts):
    return bool(parts[2])
''',
        },
    )

    # 10. Signature change plus a broad exception handler.
    case(
        "10-signature-and-broad-except",
        "Retry wrapper added: signature changed and Exception caught broadly.",
        old={
            "svc/client.py": '''\
def get(url):
    return _http_get(url)


def _http_get(url):
    raise NotImplementedError
''',
        },
        new={
            "svc/client.py": '''\
def get(url, retries=3):
    for attempt in range(retries):
        try:
            return _http_get(url)
        except Exception:  # BUG:error_handling
            if attempt == retries - 1:
                raise
    return None


def _http_get(url):
    raise NotImplementedError
''',
        },
    )

    # 11. Test-file change: triage should spend no LLM calls here.
    case(
        "11-test-file-change",
        "Only a test file changed; rules still run, LLM does not.",
        old={
            "tests/test_stats.py": '''\
from svc.stats import total


def test_total():
    assert total([1, 2, 3]) == 6
''',
        },
        new={
            "tests/test_stats.py": '''\
from svc.stats import total


def test_total():
    assert total([1, 2, 3]) == 6


def test_total_empty():
    assert total([]) == 0
''',
        },
    )

    # 12. Resource handling regression: open() without with.
    case(
        "12-file-handle-leak",
        "Rewrite drops the with-block around open().",
        old={
            "svc/export.py": '''\
def export_rows(rows, path):
    with open(path, "w") as fh:
        for row in rows:
            fh.write(f"{row}\\n")
''',
        },
        new={
            "svc/export.py": '''\
def export_rows(rows, path):
    fh = open(path, "w")  # BUG:maintainability
    for row in rows:
        fh.write(f"{row}\\n")
    fh.close()
''',
        },
    )


if __name__ == "__main__":
    main()
