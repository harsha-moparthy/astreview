"""Finding deduplication and suppression.

Rules and the LLM can flag the same lines; overlapping findings of the same
category collapse to the highest-confidence one (rule findings win ties --
they are the more precise instrument). A suppression file silences known
false positives by rule id or path prefix, closing the feedback loop.
"""

from __future__ import annotations

import json
from pathlib import Path

from .model import Finding

_OVERLAP_SLACK = 2  # lines


def _overlaps(a: Finding, b: Finding) -> bool:
    return a.line <= b.end_line + _OVERLAP_SLACK and b.line <= a.end_line + _OVERLAP_SLACK


def dedup_findings(findings: list[Finding]) -> list[Finding]:
    """Collapse same-path same-category overlapping findings."""
    # Rule findings first, then by confidence: the kept finding is the winner.
    ordered = sorted(
        findings,
        key=lambda f: (f.source != "rule", -f.confidence, f.path, f.line),
    )
    kept: list[Finding] = []
    for f in ordered:
        duplicate = any(
            k.path == f.path and k.category == f.category and _overlaps(k, f) for k in kept
        )
        if not duplicate:
            kept.append(f)
    kept.sort(key=lambda f: (f.path, f.line, f.category))
    return kept


def load_suppressions(path: Path) -> dict:
    """Suppression file: {"rule_ids": [...], "path_prefixes": [...]}."""
    if not path.exists():
        return {"rule_ids": [], "path_prefixes": []}
    data = json.loads(path.read_text())
    return {
        "rule_ids": list(data.get("rule_ids", [])),
        "path_prefixes": list(data.get("path_prefixes", [])),
    }


def apply_suppressions(findings: list[Finding], suppressions: dict) -> list[Finding]:
    rule_ids = set(suppressions.get("rule_ids", []))
    prefixes = tuple(suppressions.get("path_prefixes", []))
    return [
        f
        for f in findings
        if not (f.rule_id and f.rule_id in rule_ids)
        and not (prefixes and f.path.startswith(prefixes))
    ]
