"""Review orchestration.

Pipeline per file: parse diff -> semantic diff -> rule checks on changed
lines -> triage hunks -> LLM review of surviving hunks with retrieved
context -> anchor filtering -> dedup -> suppressions.

`baseline_review` is the naive comparator: the entire diff in one prompt,
no triage, no anchor filtering. The eval harness measures both.
"""

from __future__ import annotations

from pathlib import Path

from .context import build_context
from .dedup import apply_suppressions, dedup_findings, load_suppressions
from .diffparse import diff_file_pair, render_unified_diff
from .llm import SYSTEM_PROMPT, Provider, estimate_tokens, parse_findings
from .model import Hunk, ReviewResult
from .rules import run_rules
from .semdiff import semantic_diff
from .triage import triage_hunks

FilePair = tuple[str, str]  # (old_source, new_source)


def _numbered_hunk(hunk: Hunk) -> str:
    """Hunk body with new-file line numbers; changed lines are marked `+`."""
    out: list[str] = []
    new_ln = hunk.new_start
    for line in hunk.lines:
        if line.startswith("-"):
            out.append(f"     - |{line[1:]}")
            continue
        marker = "+" if line.startswith("+") else " "
        out.append(f"{new_ln:>6} |{marker}{line[1:]}")
        new_ln += 1
    return "\n".join(out)


def _hunk_prompt(context: str, hunk: Hunk) -> str:
    return (
        f"{context}\n\n"
        "Diff hunk (new-file line numbers on the left; `+` marks changed lines --\n"
        "only comment on changed lines):\n"
        f"{_numbered_hunk(hunk)}"
    )


def review_files(
    pairs: dict[str, FilePair],
    provider: Provider,
    suppressions_path: Path | None = None,
) -> ReviewResult:
    """Run the full pipeline over {path: (old_source, new_source)}."""
    result = ReviewResult()

    for path in sorted(pairs):
        old, new = pairs[path]
        if not path.endswith(".py"):
            continue
        fd = diff_file_pair(path, old, new)
        if fd is None:
            continue
        changes = semantic_diff(path, old, new)
        result.changes.extend(changes)

        changed_lines = set(fd.added_lines)
        result.findings.extend(run_rules(path, new, changed_lines))

        for decision in triage_hunks(fd, changes):
            if not decision.send_to_llm:
                result.skipped_hunks.append(
                    f"{path}@{decision.hunk.new_start}: {decision.reason}"
                )
                continue
            context = build_context(path, new, decision.hunk)
            prompt = _hunk_prompt(context, decision.hunk)
            raw = provider.complete(SYSTEM_PROMPT, prompt)
            result.llm_calls += 1
            result.tokens_sent += estimate_tokens(SYSTEM_PROMPT) + estimate_tokens(prompt)
            result.tokens_received += estimate_tokens(raw)
            valid = set(decision.hunk.added_lines)
            result.findings.extend(parse_findings(path, raw, valid_lines=valid))

    result.findings = dedup_findings(result.findings)
    if suppressions_path is not None:
        result.findings = apply_suppressions(
            result.findings, load_suppressions(suppressions_path)
        )
    return result


def _numbered_diff(path: str, old: str, new: str) -> str:
    """Whole-file diff with new-file line numbers (baseline prompt body)."""
    fd = diff_file_pair(path, old, new)
    if fd is None:
        return ""
    parts = [f"File: {path}"]
    parts.extend(_numbered_hunk(h) for h in fd.hunks)
    return "\n".join(parts)


def baseline_review(pairs: dict[str, FilePair], provider: Provider) -> ReviewResult:
    """Naive whole-diff-prompt baseline: one call, everything in context."""
    result = ReviewResult()
    blocks: list[tuple[str, str]] = []
    for path in sorted(pairs):
        old, new = pairs[path]
        if not path.endswith(".py"):
            continue
        if render_unified_diff(path, old, new):
            blocks.append((path, _numbered_diff(path, old, new)))

    for path, block in blocks:
        prompt = (
            "Review this pull-request diff and report all issues you see:\n\n" + block
        )
        raw = provider.complete(SYSTEM_PROMPT, prompt)
        result.llm_calls += 1
        result.tokens_sent += estimate_tokens(SYSTEM_PROMPT) + estimate_tokens(prompt)
        result.tokens_received += estimate_tokens(raw)
        # No anchor filtering and no triage: this is the point of the baseline.
        result.findings.extend(parse_findings(path, raw, valid_lines=None))

    result.findings = dedup_findings(result.findings)
    return result


def load_pairs_from_dirs(old_dir: Path, new_dir: Path) -> dict[str, FilePair]:
    """Pair up .py files across two directory snapshots."""
    old_files = {p.relative_to(old_dir).as_posix(): p for p in old_dir.rglob("*.py")}
    new_files = {p.relative_to(new_dir).as_posix(): p for p in new_dir.rglob("*.py")}
    pairs: dict[str, FilePair] = {}
    for rel in sorted(old_files.keys() | new_files.keys()):
        old = old_files[rel].read_text() if rel in old_files else ""
        new = new_files[rel].read_text() if rel in new_files else ""
        pairs[rel] = (old, new)
    return pairs


def render_markdown(result: ReviewResult) -> str:
    """Human-readable review output."""
    lines = ["# Review", ""]
    if not result.findings:
        lines.append("No findings.")
    for f in result.findings:
        anchor = f"{f.path}:{f.line}" + (f"-{f.end_line}" if f.end_line != f.line else "")
        tag = f.rule_id or f.source
        lines.append(
            f"- **{anchor}** [{f.category}] (confidence {f.confidence:.2f}, {tag}): {f.message}"
        )
    lines.append("")
    lines.append(
        f"_{result.llm_calls} LLM call(s), ~{result.tokens_sent} tokens sent, "
        f"est. ${result.estimated_cost_usd:.4f}; {len(result.skipped_hunks)} hunk(s) "
        "skipped by triage._"
    )
    if result.skipped_hunks:
        lines.append("")
        lines.append("<details><summary>Skipped hunks</summary>")
        lines.extend(f"- {s}" for s in result.skipped_hunks)
        lines.append("</details>")
    return "\n".join(lines)
