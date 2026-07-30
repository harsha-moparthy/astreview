"""Hunk triage: decide which hunks earn an LLM call.

The false-positive budget is spent where the semantic diff says behavior may
have changed. Hunks fully explained by renames, docstring edits, or
reformatting are skipped with an explicit reason (auditable, testable).
"""

from __future__ import annotations

from dataclasses import dataclass

from .model import ChangeKind, FileDiff, Hunk, SymbolChange

# Change kinds that cannot introduce a behavior bug by themselves.
_SAFE_KINDS = {
    ChangeKind.PURE_RENAME,
    ChangeKind.DOCSTRING_ONLY,
    ChangeKind.FORMATTING_ONLY,
}


@dataclass(frozen=True)
class TriageDecision:
    hunk: Hunk
    send_to_llm: bool
    reason: str


def _is_test_path(path: str) -> bool:
    parts = path.split("/")
    name = parts[-1]
    return (
        "tests" in parts
        or "test" in parts
        or name.startswith("test_")
        or name.endswith("_test.py")
    )


def _covering_changes(hunk: Hunk, changes: list[SymbolChange]) -> list[SymbolChange]:
    """Symbol changes whose new-file span covers any added line of the hunk."""
    covering: list[SymbolChange] = []
    for line in hunk.added_lines:
        for change in changes:
            if change.new_span and change.new_span[0] <= line <= change.new_span[1]:
                covering.append(change)
                break
    return covering


def triage_hunks(file_diff: FileDiff, changes: list[SymbolChange]) -> list[TriageDecision]:
    """Classify every hunk of a file as LLM-worthy or skippable."""
    decisions: list[TriageDecision] = []
    is_test = _is_test_path(file_diff.path)

    for hunk in file_diff.hunks:
        added = hunk.added_lines
        if not added:
            decisions.append(
                TriageDecision(hunk, send_to_llm=False, reason="pure deletion")
            )
            continue
        if is_test:
            decisions.append(
                TriageDecision(
                    hunk, send_to_llm=False, reason="test file (rules only, no LLM spend)"
                )
            )
            continue
        covering = _covering_changes(hunk, changes)
        if covering and len(covering) == len(added):
            kinds = {c.kind for c in covering}
            if kinds <= _SAFE_KINDS:
                names = ", ".join(sorted({str(c.kind) for c in covering}))
                decisions.append(
                    TriageDecision(hunk, send_to_llm=False, reason=f"safe change ({names})")
                )
                continue
        decisions.append(TriageDecision(hunk, send_to_llm=True, reason="behavioral change"))
    return decisions
