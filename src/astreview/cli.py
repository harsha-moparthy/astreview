"""Command-line interface.

  astreview semdiff --old DIR --new DIR          classified symbol changes
  astreview review  --old DIR --new DIR          full review (markdown or JSON)
  astreview eval    --corpus DIR --out FILE      pipeline-vs-baseline metrics
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .evalharness import load_corpus, render_report, run_eval
from .llm import get_provider
from .review import load_pairs_from_dirs, render_markdown, review_files
from .semdiff import semantic_diff


def _cmd_semdiff(args: argparse.Namespace) -> int:
    pairs = load_pairs_from_dirs(Path(args.old), Path(args.new))
    for path, (old, new) in pairs.items():
        for change in semantic_diff(path, old, new):
            span = change.new_span or change.old_span
            name = change.new_name or change.old_name
            detail = f"  {change.detail}" if change.detail else ""
            print(f"{path}:{span[0] if span else '?'} {change.kind:<20} {name}{detail}")
    return 0


def _cmd_review(args: argparse.Namespace) -> int:
    provider = get_provider(args.provider)
    pairs = load_pairs_from_dirs(Path(args.old), Path(args.new))
    suppressions = Path(args.suppressions) if args.suppressions else None
    result = review_files(pairs, provider, suppressions_path=suppressions)
    if args.json:
        payload = {
            "findings": [f.to_dict() for f in result.findings],
            "skipped_hunks": result.skipped_hunks,
            "llm_calls": result.llm_calls,
            "tokens_sent": result.tokens_sent,
            "estimated_cost_usd": round(result.estimated_cost_usd, 5),
        }
        print(json.dumps(payload, indent=2))
    else:
        print(render_markdown(result))
    return 0


def _cmd_eval(args: argparse.Namespace) -> int:
    provider = get_provider(args.provider)
    cases = load_corpus(Path(args.corpus))
    report = run_eval(cases, provider)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2) + "\n")
        md = out.with_suffix(".md")
        md.write_text(render_report(report))
        print(f"wrote {out} and {md}")
    print(render_report(report))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="astreview", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("semdiff", help="classified symbol-level changes")
    p.add_argument("--old", required=True, help="directory with the old file versions")
    p.add_argument("--new", required=True, help="directory with the new file versions")
    p.set_defaults(func=_cmd_semdiff)

    p = sub.add_parser("review", help="run the full review pipeline")
    p.add_argument("--old", required=True)
    p.add_argument("--new", required=True)
    p.add_argument(
        "--provider",
        default="heuristic",
        choices=["heuristic", "openai", "mock"],
        help="LLM provider (heuristic = offline deterministic stand-in)",
    )
    p.add_argument("--suppressions", default=None, help="suppressions JSON file")
    p.add_argument("--json", action="store_true", help="emit JSON instead of markdown")
    p.set_defaults(func=_cmd_review)

    p = sub.add_parser("eval", help="run the corpus evaluation")
    p.add_argument("--corpus", required=True)
    p.add_argument("--provider", default="heuristic", choices=["heuristic", "openai", "mock"])
    p.add_argument("--out", default=None, help="write JSON report here (plus .md next to it)")
    p.set_defaults(func=_cmd_eval)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
