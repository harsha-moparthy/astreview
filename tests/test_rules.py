from astreview.rules import run_rules


def rule_ids(findings):
    return {f.rule_id for f in findings}


def all_lines(src):
    return set(range(1, src.count("\n") + 2))


def test_mutable_default_flagged():
    src = "def f(x, cache={}):\n    return cache\n"
    assert "mutable-default-arg" in rule_ids(run_rules("a.py", src, all_lines(src)))


def test_mutable_default_call_form_flagged():
    src = "def f(x, cache=dict()):\n    return cache\n"
    assert "mutable-default-arg" in rule_ids(run_rules("a.py", src, all_lines(src)))


def test_none_default_not_flagged():
    src = "def f(x, cache=None):\n    return cache\n"
    assert "mutable-default-arg" not in rule_ids(run_rules("a.py", src, all_lines(src)))


def test_bare_except_flagged_typed_except_not():
    bare = "try:\n    x = 1\nexcept:\n    raise ValueError\n"
    typed = "try:\n    x = 1\nexcept OSError:\n    raise ValueError\n"
    assert "bare-except" in rule_ids(run_rules("a.py", bare, all_lines(bare)))
    assert "bare-except" not in rule_ids(run_rules("a.py", typed, all_lines(typed)))


def test_silent_except_flagged():
    src = "try:\n    x = 1\nexcept OSError:\n    pass\n"
    assert "silent-except" in rule_ids(run_rules("a.py", src, all_lines(src)))


def test_except_with_logging_not_silent():
    src = "try:\n    x = 1\nexcept OSError:\n    log()\n"
    assert "silent-except" not in rule_ids(run_rules("a.py", src, all_lines(src)))


def test_eval_flagged():
    src = "def f(expr):\n    return eval(expr)\n"
    findings = run_rules("a.py", src, all_lines(src))
    assert "eval-exec" in rule_ids(findings)
    assert any(f.category == "security" for f in findings)


def test_none_comparison_flagged():
    src = "def f(x):\n    return x == None\n"
    assert "none-comparison" in rule_ids(run_rules("a.py", src, all_lines(src)))


def test_is_none_not_flagged():
    src = "def f(x):\n    return x is None\n"
    assert "none-comparison" not in rule_ids(run_rules("a.py", src, all_lines(src)))


def test_shell_true_flagged():
    src = "import subprocess\n\ndef f(cmd):\n    subprocess.run(cmd, shell=True)\n"
    assert "subprocess-shell-true" in rule_ids(run_rules("a.py", src, all_lines(src)))


def test_findings_outside_changed_lines_dropped():
    src = "def f(x, cache={}):\n    return cache\n\ndef g():\n    return 1\n"
    findings = run_rules("a.py", src, changed_lines={4, 5})
    assert findings == []


def test_no_changed_lines_short_circuits():
    src = "def f(x, cache={}):\n    return cache\n"
    assert run_rules("a.py", src, set()) == []
