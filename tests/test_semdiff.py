from astreview.model import ChangeKind
from astreview.semdiff import enclosing_symbol, extract_symbols, semantic_diff


def kinds(changes):
    return {c.kind for c in changes}


def test_extract_symbols_qualified_names():
    src = (
        "class Store:\n"
        '    """A store."""\n'
        "    def get(self, key):\n"
        "        return self._d[key]\n"
        "\n"
        "def helper():\n"
        "    return 1\n"
    )
    syms = {s.qualname: s for s in extract_symbols(src)}
    assert set(syms) == {"Store", "Store.get", "helper"}
    assert syms["Store"].docstring == '"""A store."""'
    assert syms["Store.get"].kind == "function"


def test_behavior_change_detected():
    old = "def f(x):\n    return x\n"
    new = "def f(x):\n    return x + 1\n"
    changes = semantic_diff("a.py", old, new)
    assert kinds(changes) == {ChangeKind.BEHAVIOR_CHANGE}


def test_signature_change_detected():
    old = "def f(x):\n    return x\n"
    new = "def f(x, y=0):\n    return x\n"
    changes = semantic_diff("a.py", old, new)
    assert kinds(changes) == {ChangeKind.SIGNATURE_CHANGE}


def test_pure_rename_detected():
    old = "def make_report(rows):\n    return len(rows)\n"
    new = "def build_report(rows):\n    return len(rows)\n"
    changes = semantic_diff("a.py", old, new)
    assert kinds(changes) == {ChangeKind.PURE_RENAME}
    change = changes[0]
    assert change.old_name == "make_report"
    assert change.new_name == "build_report"


def test_rename_with_body_change_is_add_plus_remove():
    old = "def make_report(rows):\n    return len(rows)\n"
    new = "def build_report(rows):\n    return len(rows) + 1\n"
    changes = semantic_diff("a.py", old, new)
    assert kinds(changes) == {ChangeKind.ADDED, ChangeKind.REMOVED}


def test_docstring_only_change():
    old = 'def f():\n    """Old."""\n    return 1\n'
    new = 'def f():\n    """New and better."""\n    return 1\n'
    changes = semantic_diff("a.py", old, new)
    assert kinds(changes) == {ChangeKind.DOCSTRING_ONLY}


def test_formatting_only_change():
    old = "def f(a, b):\n    return g(a, b, 1)\n"
    new = "def f(a, b):\n    return g(\n        a,\n        b,\n        1,\n    )\n"
    changes = semantic_diff("a.py", old, new)
    assert kinds(changes) == {ChangeKind.FORMATTING_ONLY}


def test_comment_only_change_is_formatting():
    old = "def f(x):\n    return x * 2\n"
    new = "def f(x):\n    # doubled for the API contract\n    return x * 2\n"
    changes = semantic_diff("a.py", old, new)
    assert kinds(changes) == {ChangeKind.FORMATTING_ONLY}


def test_added_and_removed():
    old = "def gone():\n    return 1\n"
    new = "def fresh():\n    return 2\n"
    changes = semantic_diff("a.py", old, new)
    assert kinds(changes) == {ChangeKind.ADDED, ChangeKind.REMOVED}


def test_enclosing_symbol_innermost():
    src = (
        "class C:\n"
        "    def m(self):\n"
        "        return 1\n"
    )
    syms = extract_symbols(src)
    sym = enclosing_symbol(syms, 3)
    assert sym is not None
    assert sym.qualname == "C.m"


def test_paren_reflow_is_formatting_only():
    old = 'def f(t, c):\n    return "S" + c + " F" + t\n'
    new = (
        'def f(t, c):\n    return (\n        "S"\n'
        '        + c\n        + " F"\n        + t\n    )\n'
    )
    changes = semantic_diff("a.py", old, new)
    assert kinds(changes) == {ChangeKind.FORMATTING_ONLY}


def test_precedence_change_is_behavior_change():
    old = "def f(a, b, c):\n    return a + b * c\n"
    new = "def f(a, b, c):\n    return (a + b) * c\n"
    changes = semantic_diff("a.py", old, new)
    assert kinds(changes) == {ChangeKind.BEHAVIOR_CHANGE}
