"""Evaluation harness.

Corpus cases are JSON files with old/new file contents plus labeled bug
locations (weak labels: the lines a later fix-up commit touched, or the lines
where a bug was deliberately injected). A finding is a true positive when it
lands within LINE_SLACK lines of a labeled bug in the same file.

Reports precision/recall, per-category precision, and cost for the pipeline
and for the naive whole-diff-prompt baseline.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from .llm import Provider
from .model import Finding, ReviewResult
from .review import baseline_review, review_files

LINE_SLACK = 2


@dataclass(frozen=True)
class BugLabel:
    path: str
    line: int
    category: str


@dataclass(frozen=True)
class Case:
    name: str
    description: str
    old_files: dict[str, str]
    new_files: dict[str, str]
    bugs: tuple[BugLabel, ...]

    @property
    def pairs(self) -> dict[str, tuple[str, str]]:
        paths = sorted(self.old_files.keys() | self.new_files.keys())
        return {
            p: (self.old_files.get(p, ""), self.new_files.get(p, "")) for p in paths
        }


def load_corpus(corpus_dir: Path) -> list[Case]:
    cases: list[Case] = []
    for path in sorted(corpus_dir.glob("*.json")):
        data = json.loads(path.read_text())
        cases.append(
            Case(
                name=data["name"],
                description=data.get("description", ""),
                old_files=data["old_files"],
                new_files=data["new_files"],
                bugs=tuple(BugLabel(**b) for b in data.get("bugs", [])),
            )
        )
    if not cases:
        raise FileNotFoundError(f"no corpus cases in {corpus_dir}")
    return cases


def _matches(finding: Finding, bug: BugLabel) -> bool:
    return finding.path == bug.path and abs(finding.line - bug.line) <= LINE_SLACK


@dataclass
class EvalStats:
    true_positives: int = 0
    false_positives: int = 0
    bugs_total: int = 0
    bugs_found: int = 0
    llm_calls: int = 0
    tokens_sent: int = 0
    cost_usd: float = 0.0
    latency_s: float = 0.0
    by_category: dict[str, list[int]] = field(default_factory=dict)  # cat -> [tp, fp]

    @property
    def precision(self) -> float:
        total = self.true_positives + self.false_positives
        return self.true_positives / total if total else 0.0

    @property
    def recall(self) -> float:
        return self.bugs_found / self.bugs_total if self.bugs_total else 0.0

    def to_dict(self) -> dict:
        return {
            "precision": round(self.precision, 3),
            "recall": round(self.recall, 3),
            "true_positives": self.true_positives,
            "false_positives": self.false_positives,
            "bugs_total": self.bugs_total,
            "bugs_found": self.bugs_found,
            "llm_calls": self.llm_calls,
            "tokens_sent": self.tokens_sent,
            "cost_usd": round(self.cost_usd, 5),
            "latency_s": round(self.latency_s, 3),
            "by_category": {
                cat: {"tp": tp, "fp": fp, "precision": round(tp / (tp + fp), 3) if tp + fp else 0.0}
                for cat, (tp, fp) in sorted(self.by_category.items())
            },
        }


def _score(result: ReviewResult, bugs: tuple[BugLabel, ...], stats: EvalStats) -> None:
    found: set[int] = set()
    for finding in result.findings:
        hit = False
        for i, bug in enumerate(bugs):
            if _matches(finding, bug):
                hit = True
                found.add(i)
        tp_fp = stats.by_category.setdefault(str(finding.category), [0, 0])
        if hit:
            stats.true_positives += 1
            tp_fp[0] += 1
        else:
            stats.false_positives += 1
            tp_fp[1] += 1
    stats.bugs_total += len(bugs)
    stats.bugs_found += len(found)
    stats.llm_calls += result.llm_calls
    stats.tokens_sent += result.tokens_sent
    stats.cost_usd += result.estimated_cost_usd


def run_eval(cases: list[Case], provider: Provider) -> dict:
    """Evaluate pipeline and baseline over the corpus; return the report dict."""
    pipeline = EvalStats()
    baseline = EvalStats()
    per_case: list[dict] = []

    for case in cases:
        t0 = time.perf_counter()
        pr = review_files(case.pairs, provider)
        pipeline.latency_s += time.perf_counter() - t0
        _score(pr, case.bugs, pipeline)

        t0 = time.perf_counter()
        br = baseline_review(case.pairs, provider)
        baseline.latency_s += time.perf_counter() - t0
        _score(br, case.bugs, baseline)

        per_case.append(
            {
                "name": case.name,
                "bugs": len(case.bugs),
                "pipeline_findings": len(pr.findings),
                "baseline_findings": len(br.findings),
                "skipped_hunks": len(pr.skipped_hunks),
            }
        )

    return {
        "provider": provider.name,
        "cases": len(cases),
        "line_slack": LINE_SLACK,
        "pipeline": pipeline.to_dict(),
        "baseline": baseline.to_dict(),
        "per_case": per_case,
    }


def render_report(report: dict) -> str:
    """Markdown summary of an eval report."""
    p, b = report["pipeline"], report["baseline"]
    lines = [
        f"# Eval report ({report['cases']} cases, provider `{report['provider']}`)",
        "",
        "| metric | pipeline | naive whole-diff baseline |",
        "|---|---|---|",
        f"| precision | **{p['precision']:.3f}** | {b['precision']:.3f} |",
        f"| recall | {p['recall']:.3f} | {b['recall']:.3f} |",
        f"| findings (TP/FP) | {p['true_positives']}/{p['false_positives']} "
        f"| {b['true_positives']}/{b['false_positives']} |",
        f"| LLM calls | {p['llm_calls']} | {b['llm_calls']} |",
        f"| tokens sent | {p['tokens_sent']} | {b['tokens_sent']} |",
        f"| est. cost (USD) | {p['cost_usd']:.5f} | {b['cost_usd']:.5f} |",
        f"| wall time (s) | {p['latency_s']:.3f} | {b['latency_s']:.3f} |",
        "",
        "## Pipeline precision by finding category",
        "",
        "| category | TP | FP | precision |",
        "|---|---|---|---|",
    ]
    for cat, row in p["by_category"].items():
        lines.append(f"| {cat} | {row['tp']} | {row['fp']} | {row['precision']:.3f} |")
    lines += [
        "",
        "## Per case",
        "",
        "| case | bugs | pipeline findings | baseline findings | hunks skipped |",
        "|---|---|---|---|---|",
    ]
    for c in report["per_case"]:
        lines.append(
            f"| {c['name']} | {c['bugs']} | {c['pipeline_findings']} "
            f"| {c['baseline_findings']} | {c['skipped_hunks']} |"
        )
    lines.append("")
    return "\n".join(lines)
