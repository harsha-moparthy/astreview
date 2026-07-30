"""Rule-based mechanical checks.

These cover finding classes where an AST pattern is near-conclusive, so no
LLM call is spent on them and confidence is high by construction. Every rule
walks the tree-sitter AST of the *new* file and only reports nodes that
intersect lines actually changed by the diff.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass

from tree_sitter import Node

from .model import Category, Finding
from .semdiff import parse_source

_MUTABLE_DEFAULT_TYPES = {"list", "dictionary", "set"}
_MUTABLE_CALLS = {"list", "dict", "set"}


@dataclass(frozen=True)
class Rule:
    rule_id: str
    category: Category
    confidence: float
    message: str
    matcher: Callable[[Node], bool]


def _walk(node: Node) -> Iterator[Node]:
    yield node
    for child in node.children:
        yield from _walk(child)


def _text(node: Node) -> str:
    return node.text.decode("utf-8") if node.text else ""


def _is_mutable_default(node: Node) -> bool:
    if node.type != "default_parameter":
        return False
    value = node.child_by_field_name("value")
    if value is None:
        return False
    if value.type in _MUTABLE_DEFAULT_TYPES:
        return True
    if value.type == "call":
        fn = value.child_by_field_name("function")
        return fn is not None and _text(fn) in _MUTABLE_CALLS
    return False


def _is_bare_except(node: Node) -> bool:
    if node.type != "except_clause":
        return False
    # `except:` has no expression child between the keyword and the colon.
    return not any(c.is_named and c.type != "block" for c in node.children)


def _is_silent_except(node: Node) -> bool:
    """`except ...:` whose body is only `pass` (swallowed exception)."""
    if node.type != "except_clause":
        return False
    block = next((c for c in node.children if c.type == "block"), None)
    if block is None:
        return False
    stmts = [c for c in block.children if c.is_named and c.type != "comment"]
    return len(stmts) == 1 and stmts[0].type == "pass_statement"


def _is_eval_exec(node: Node) -> bool:
    if node.type != "call":
        return False
    fn = node.child_by_field_name("function")
    return fn is not None and _text(fn) in {"eval", "exec"}


def _is_none_comparison(node: Node) -> bool:
    if node.type != "comparison_operator":
        return False
    ops = {_text(c) for c in node.children if not c.is_named}
    operands = {_text(c) for c in node.children if c.is_named}
    return bool(ops & {"==", "!="}) and "None" in operands


def _is_shell_true(node: Node) -> bool:
    if node.type != "keyword_argument":
        return False
    name = node.child_by_field_name("name")
    value = node.child_by_field_name("value")
    return (
        name is not None
        and value is not None
        and _text(name) == "shell"
        and _text(value) == "True"
    )


RULES: tuple[Rule, ...] = (
    Rule(
        rule_id="mutable-default-arg",
        category=Category.BUG,
        confidence=0.95,
        message=(
            "Mutable default argument: the same object is shared across calls. "
            "Use `None` and construct inside the function."
        ),
        matcher=_is_mutable_default,
    ),
    Rule(
        rule_id="bare-except",
        category=Category.ERROR_HANDLING,
        confidence=0.9,
        message=(
            "Bare `except:` catches SystemExit/KeyboardInterrupt too. "
            "Catch a specific exception type."
        ),
        matcher=_is_bare_except,
    ),
    Rule(
        rule_id="silent-except",
        category=Category.ERROR_HANDLING,
        confidence=0.85,
        message=(
            "Exception swallowed with `pass`: failures here disappear without a trace. "
            "Log it or narrow the handler."
        ),
        matcher=_is_silent_except,
    ),
    Rule(
        rule_id="eval-exec",
        category=Category.SECURITY,
        confidence=0.9,
        message="`eval`/`exec` on data is an injection risk. Prefer a safe parser or dispatch.",
        matcher=_is_eval_exec,
    ),
    Rule(
        rule_id="none-comparison",
        category=Category.MAINTAINABILITY,
        confidence=0.9,
        message="Comparison to `None` with `==`/`!=`; use `is` / `is not`.",
        matcher=_is_none_comparison,
    ),
    Rule(
        rule_id="subprocess-shell-true",
        category=Category.SECURITY,
        confidence=0.85,
        message=(
            "`shell=True` invites command injection when any argument is derived "
            "from input. Pass an argv list instead."
        ),
        matcher=_is_shell_true,
    ),
)


def run_rules(path: str, new_source: str, changed_lines: set[int]) -> list[Finding]:
    """Run all rules over the new file, reporting only changed-line hits."""
    if not changed_lines:
        return []
    root = parse_source(new_source)
    findings: list[Finding] = []
    for node in _walk(root):
        start = node.start_point[0] + 1
        end = node.end_point[0] + 1
        if not any(start <= ln <= end for ln in changed_lines):
            continue
        for rule in RULES:
            if rule.matcher(node):
                findings.append(
                    Finding(
                        path=path,
                        line=start,
                        end_line=end,
                        category=rule.category,
                        confidence=rule.confidence,
                        message=rule.message,
                        source="rule",
                        rule_id=rule.rule_id,
                    )
                )
    return findings
