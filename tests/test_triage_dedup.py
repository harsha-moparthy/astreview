from astreview.dedup import apply_suppressions, dedup_findings
from astreview.diffparse import diff_file_pair
from astreview.model import Category, Finding
from astreview.semdiff import semantic_diff
from astreview.triage import triage_hunks


def _decisions(path, old, new):
    fd = diff_file_pair(path, old, new)
    assert fd is not None
    return triage_hunks(fd, semantic_diff(path, old, new))


def test_rename_hunk_skipped():
    old = "def make_report(rows):\n    return len(rows)\n"
    new = "def build_report(rows):\n    return len(rows)\n"
    decisions = _decisions("a.py", old, new)
    assert all(not d.send_to_llm for d in decisions)
    assert any("safe change" in d.reason for d in decisions)


def test_behavior_hunk_sent():
    old = "def f(x):\n    return x\n"
    new = "def f(x):\n    return x + 1\n"
    decisions = _decisions("a.py", old, new)
    assert any(d.send_to_llm for d in decisions)


def test_test_file_never_sent():
    old = "def test_a():\n    assert 1\n"
    new = "def test_a():\n    assert 1\n\ndef test_b():\n    assert 2\n"
    decisions = _decisions("tests/test_x.py", old, new)
    assert all(not d.send_to_llm for d in decisions)


def test_docstring_hunk_skipped():
    old = 'def f():\n    """Old."""\n    return 1\n'
    new = 'def f():\n    """New, longer, better."""\n    return 1\n'
    decisions = _decisions("a.py", old, new)
    assert all(not d.send_to_llm for d in decisions)


def _finding(line=5, category=Category.BUG, confidence=0.5, source="llm", rule_id=""):
    return Finding(
        path="a.py",
        line=line,
        end_line=line,
        category=category,
        confidence=confidence,
        message="m",
        source=source,
        rule_id=rule_id,
    )


def test_dedup_keeps_highest_confidence():
    low = _finding(confidence=0.4)
    high = _finding(line=6, confidence=0.9)
    kept = dedup_findings([low, high])
    assert len(kept) == 1
    assert kept[0].confidence == 0.9


def test_rule_finding_wins_over_llm_duplicate():
    rule = _finding(confidence=0.6, source="rule", rule_id="bare-except")
    llm = _finding(line=6, confidence=0.9)
    kept = dedup_findings([rule, llm])
    assert len(kept) == 1
    assert kept[0].source == "rule"


def test_different_categories_not_merged():
    a = _finding(category=Category.BUG)
    b = _finding(category=Category.SECURITY)
    assert len(dedup_findings([a, b])) == 2


def test_distant_findings_not_merged():
    a = _finding(line=5)
    b = _finding(line=50)
    assert len(dedup_findings([a, b])) == 2


def test_suppressions_by_rule_and_path():
    findings = [
        _finding(source="rule", rule_id="bare-except"),
        _finding(line=30, source="llm"),
    ]
    kept = apply_suppressions(findings, {"rule_ids": ["bare-except"], "path_prefixes": []})
    assert len(kept) == 1 and kept[0].source == "llm"
    kept = apply_suppressions(findings, {"rule_ids": [], "path_prefixes": ["a."]})
    assert kept == []
