import json

from astreview.llm import HeuristicProvider, MockProvider, parse_findings
from astreview.review import baseline_review, render_markdown, review_files


def test_parse_findings_valid_json():
    raw = json.dumps(
        [
            {
                "line": 3,
                "end_line": 4,
                "category": "bug",
                "confidence": 0.8,
                "message": "off by one",
            }
        ]
    )
    findings = parse_findings("a.py", raw)
    assert len(findings) == 1
    f = findings[0]
    assert (f.line, f.end_line, str(f.category), f.source) == (3, 4, "bug", "llm")


def test_parse_findings_fenced_and_prose():
    raw = (
        'Sure! Here you go:\n```json\n'
        '[{"line": 2, "category": "security", "confidence": 1.5, "message": "x"}]\n```'
    )
    findings = parse_findings("a.py", raw)
    assert len(findings) == 1
    assert findings[0].confidence == 1.0  # clamped


def test_parse_findings_garbage_and_bad_entries():
    assert parse_findings("a.py", "not json at all") == []
    raw = json.dumps(
        [{"category": "bug"}, "nope", {"line": 1, "category": "invalid", "message": "m"}]
    )
    assert parse_findings("a.py", raw) == []


def test_parse_findings_anchor_filter():
    raw = json.dumps(
        [
            {"line": 3, "category": "bug", "confidence": 0.9, "message": "real"},
            {"line": 99, "category": "bug", "confidence": 0.9, "message": "hallucinated"},
        ]
    )
    findings = parse_findings("a.py", raw, valid_lines={3})
    assert [f.line for f in findings] == [3]


def test_review_pipeline_rules_plus_llm():
    old = {"svc/a.py": "def f(x):\n    return x\n"}
    new = {"svc/a.py": "def f(x, cache={}):\n    y = eval(x)\n    return y\n"}
    pairs = {"svc/a.py": (old["svc/a.py"], new["svc/a.py"])}
    mock = MockProvider(
        [
            json.dumps(
                [
                    {
                        "line": 2,
                        "category": "security",
                        "confidence": 0.7,
                        "message": "eval on input",
                    }
                ]
            )
        ]
    )
    result = review_files(pairs, mock)
    ids = {f.rule_id for f in result.findings if f.source == "rule"}
    assert {"mutable-default-arg", "eval-exec"} <= ids
    assert result.llm_calls == 1
    # The LLM's security finding at line 2 dedups against the eval-exec rule hit.
    security = [f for f in result.findings if str(f.category) == "security"]
    assert len(security) == 1
    assert security[0].source == "rule"


def test_review_skips_rename_hunks_entirely():
    old = "def make_report(rows):\n    return len(rows)\n"
    new = "def build_report(rows):\n    return len(rows)\n"
    mock = MockProvider()
    result = review_files({"a.py": (old, new)}, mock)
    assert result.llm_calls == 0
    assert result.skipped_hunks
    assert result.findings == []


def test_heuristic_provider_flags_numbered_lines():
    provider = HeuristicProvider()
    prompt = "context\n     3 |+    return total / len(values)\n"
    findings = parse_findings("a.py", provider.complete("s", prompt))
    assert any(str(f.category) == "bug" for f in findings)
    assert findings[0].line == 3


def test_baseline_reviews_context_lines_too():
    # Pre-existing smell in unchanged context: baseline flags it, pipeline must not.
    old = (
        "import time\n\n\ndef wait(job):\n    time.sleep(1)\n\n\n"
        "def make_report(rows):\n    return len(rows)\n"
    )
    new = (
        "import time\n\n\ndef wait(job):\n    time.sleep(1)\n\n\n"
        "def build_report(rows):\n    return len(rows)\n"
    )
    provider = HeuristicProvider()
    base = baseline_review({"a.py": (old, new)}, provider)
    pipe = review_files({"a.py": (old, new)}, provider)
    assert pipe.findings == []
    assert any("sleep" in f.message for f in base.findings)


def test_render_markdown_mentions_cost_and_skips():
    old = "def make_report(rows):\n    return len(rows)\n"
    new = "def build_report(rows):\n    return len(rows)\n"
    result = review_files({"a.py": (old, new)}, MockProvider())
    md = render_markdown(result)
    assert "No findings." in md
    assert "skipped by triage" in md
