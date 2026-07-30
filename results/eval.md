# Eval report (12 cases, provider `heuristic`)

| metric | pipeline | naive whole-diff baseline |
|---|---|---|
| precision | **1.000** | 0.833 |
| recall | 1.000 | 0.500 |
| findings (TP/FP) | 10/0 | 5/1 |
| LLM calls | 8 | 12 |
| tokens sent | 2112 | 2448 |
| est. cost (USD) | 0.00938 | 0.01102 |
| wall time (s) | 0.003 | 0.001 |

## Pipeline precision by finding category

| category | TP | FP | precision |
|---|---|---|---|
| bug | 3 | 0 | 1.000 |
| error_handling | 2 | 0 | 1.000 |
| maintainability | 3 | 0 | 1.000 |
| security | 2 | 0 | 1.000 |

## Per case

| case | bugs | pipeline findings | baseline findings | hunks skipped |
|---|---|---|---|---|
| 01-mutable-default | 1 | 1 | 0 | 0 |
| 02-swallowed-errors | 2 | 2 | 1 | 0 |
| 03-eval-injection | 1 | 1 | 0 | 0 |
| 04-none-and-index | 2 | 2 | 1 | 0 |
| 05-shell-injection | 1 | 1 | 0 | 0 |
| 06-zero-division | 1 | 1 | 1 | 0 |
| 07-pure-rename | 0 | 0 | 1 | 1 |
| 08-formatting-only | 0 | 0 | 0 | 1 |
| 09-docstring-only | 0 | 0 | 0 | 1 |
| 10-signature-and-broad-except | 1 | 1 | 1 | 0 |
| 11-test-file-change | 0 | 0 | 0 | 1 |
| 12-file-handle-leak | 1 | 1 | 1 | 0 |
