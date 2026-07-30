# astreview — AST-aware AI code-review bot

Line-diff prompting produces shallow review comments: the model sees hunks
without structure and pattern-matches on syntax. This bot reviews changes
**structurally** — it classifies what changed at the symbol level (signature
vs. behavior vs. pure rename vs. formatting), spends LLM budget only on hunks
that can actually contain a behavior bug, and filters anchors so a comment can
never point at a line the PR did not touch. The goal metric is the one that
decides whether developers mute the bot: **false-positive rate**.

## Pipeline

```
unified diff ─┬─> tree-sitter semantic diff ──> change kinds per symbol
              │      (signature_change | behavior_change | pure_rename |
              │       docstring_only | formatting_only | added | removed)
              │
              ├─> rule engine (AST matchers, changed lines only)
              │      mutable-default-arg, bare-except, silent-except,
              │      eval-exec, none-comparison, subprocess-shell-true
              │
              └─> hunk triage ──> LLM review of surviving hunks
                     skips: renames, docstring edits, reformatting, test files
                     context: enclosing symbol + same-file callee signatures
                     anchor filter: findings outside changed lines are dropped
                                    (a hallucinated location is a wrong finding)
                          │
                          v
            dedup (rule wins ties) ──> suppressions ──> anchored comments
                                                        {line, category, confidence}
```

Key design decisions:

- **Formatting vs. behavior is decided on the AST, not text.** Bodies are
  normalized to a comment-stripped structural token stream; separator commas
  and transparent parentheses are dropped, so a Black-style reflow with a
  trailing comma is `formatting_only`, while `(a + b) * c` vs `a + b * c`
  is correctly a `behavior_change` (precedence lives in tree nesting).
- **Renames are matched, not guessed:** an added symbol counts as a rename of
  a removed one only when signature and normalized body are both identical.
- **Rules before LLM.** Finding classes where an AST pattern is
  near-conclusive never cost a token and carry high confidence by
  construction. Overlapping LLM findings dedup against them (the rule wins:
  it is the more precise instrument).
- **Every skipped hunk carries an explicit reason** — triage is auditable
  and unit-tested, not vibes.

## Results

Corpus: 12 PR-style cases — 8 with labeled bug lines (weak labels, the lines
a fix-up commit would touch) and 4 benign honeypots (pure rename, formatting
reflow, docstring rewrite, test-only change) where **any** finding is a false
positive. Benign cases include pre-existing smells in unchanged context lines
as bait. Scoring: a finding is a true positive within ±2 lines of a label.

Run offline (deterministic `heuristic` provider, no API keys):

| metric | pipeline | naive whole-diff baseline |
|---|---|---|
| precision | **1.000** | 0.833 |
| recall | **1.000** | 0.500 |
| findings (TP/FP) | 10/0 | 5/1 |
| LLM calls | 8 | 12 |
| tokens sent | 2112 | 2448 |

Where the delta comes from, mechanically:

- Baseline FPs are context-line comments: the whole-diff prompt shows
  unchanged lines and the reviewer comments on them; the pipeline's anchor
  filter makes that impossible by construction.
- Baseline misses are the mechanical classes (mutable defaults, `eval`,
  `shell=True`, `== None`): the rules catch them deterministically, the
  one-shot prompt reviewer does not reliably.
- Triage skipped 4 hunks (rename, formatting, docstring, test file) — a third
  of the LLM spend on this corpus, and every skip is listed with its reason.

Honesty notes: the offline provider is a deterministic pattern-based stand-in
for an LLM (so CI and the eval are reproducible with zero keys); numbers with
a real model will differ — plug one in with `--provider openai`. Token counts
are a 4-chars/token estimate. The corpus is small and self-built; the harness
is the point, and `scripts/git_review.py` runs the same pipeline against real
git ranges.

## Usage

```bash
uv sync
uv run pytest                          # 52 tests
uv run python scripts/build_corpus.py  # regenerate bench/corpus/

# classified symbol-level changes between two snapshots
uv run astreview semdiff --old /path/old --new /path/new

# full review (markdown; --json for machine output)
uv run astreview review --old /path/old --new /path/new --provider heuristic

# review a real git range, straight from git objects
uv run python scripts/git_review.py /path/to/repo BASE_REF HEAD_REF

# pipeline-vs-baseline evaluation
uv run astreview eval --corpus bench/corpus --out results/eval.json

# real LLM: any OpenAI-compatible endpoint
export OPENAI_API_KEY=... # optional: OPENAI_BASE_URL, ASTREVIEW_MODEL
uv run astreview review --old old --new new --provider openai
```

Suppressions (`--suppressions suppressions.json`) close the feedback loop:

```json
{"rule_ids": ["none-comparison"], "path_prefixes": ["migrations/"]}
```

## Layout

```
src/astreview/
  diffparse.py    unified-diff parsing + generation
  semdiff.py      tree-sitter symbol extraction, normalization, classification
  rules.py        AST rule matchers (changed-lines-only reporting)
  triage.py       hunk-level LLM-worthiness decisions with reasons
  context.py      enclosing-symbol + callee-signature context per hunk
  llm.py          Provider seam: mock / heuristic (offline) / OpenAI-compatible
  dedup.py        overlap dedup + suppression file
  review.py       orchestrator + naive whole-diff baseline
  evalharness.py  corpus loading, TP/FP scoring, report rendering
  cli.py          semdiff | review | eval
bench/corpus/     12 labeled cases (generated by scripts/build_corpus.py)
results/          eval.json + eval.md from the last run
```

Python 3.12+, tree-sitter for parsing, httpx for the API provider — nothing
else at runtime.
