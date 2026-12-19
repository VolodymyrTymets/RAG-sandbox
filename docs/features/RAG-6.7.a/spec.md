# RAG-6.7.a — evaluate MMR

## Problem
RAG-6.7 built the MMR pick (ADR-144), off by default, and did not measure it. Nobody knows whether it finds more sources than the previous
best, or whether a near copy it drops held the right text.

## Goal / business value
Goal 2 of `docs/BUSINESS_MODEL.md`: a technique stays only if it beats the previous best.

## Scope
- In: three search-only runs of hybrid + MMR (λ 0.5, 20 candidates) on the golden dataset and three of hybrid alone on the same code as the
  control; the result and the verdict in `docs/EVALUATION.md` and `docs/features/RAG-6.7.a/verification.md`.
- **Out (explicit):**
  - Answer scores, the refused-case count and latency of a chat request. The "not found" check that MMR can change in `hybrid` mode
    (ADR-144) is therefore not measured.
  - Any change to code, setting defaults, λ, the pool size, the golden dataset, `scores.json` or `baseline.json`.
  - Tuning MMR after seeing the result, or a second variant (another λ or pool, with self-query, in `vector` mode): each is its own run (P2).
  - Finding out why hybrid's scores move between runs.
  - Making hybrid or MMR the default.

## The previous best
Hybrid, no reranker (maintainer, 2026-12-19: self-query's narrow gain is not carried into this run). Reranking is measured better on ranking
but stays off (maintainer, 2026-12-18); multi-query and HyDE are dropped; query rewriting is scored on another dataset. The control is run
again on today's code, because RAG-6.7 moved the choice of the last stage into a factory.

## Verdict rule, fixed before any run (the rule of RAG-6.5.a and RAG-6.6.a)
For recall@5 and MRR@5: **gain** = mean of the three MMR runs minus mean of the three control runs; **spread** = highest minus lowest of the
three control runs.
- **Kept** (setting stays, off by default): at least one gain is larger than its spread, and neither score fell by more than its spread.
- **Mixed** (one rose and the other fell, each by more than its spread): the maintainer decides.
- **Dropped** (setting stays, off): anything else.
- precision@5 is reported and does not decide. With one source per case it mostly follows recall@5 (ADR-128); MMR can part them if it drops a
  second chunk that holds the excerpt.

## Acceptance criteria
- [ ] AC1 Three hybrid runs and three hybrid + MMR runs on one commit, each scoring 40 answerable cases; the technique's header names MMR
  with λ 0.5 and 20 candidates, the control's does not.
- [ ] AC2 `verification.md` holds the commit, commands, headers, all scores, means, spread, miss lists, the cases that changed, durations,
  the verdict and what was not verified.
- [ ] AC3 `EVALUATION.md` has the MMR row in "What really works" and its "Built, not measured" line replaced.
- [ ] AC4 `api/` is unchanged, `api/eval/` included.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| The embedding read or a model call fails | the search raises (no fallback), the run fails and is reported; no case is retried alone | ADR-144 |
| The header of a technique run does not name MMR | the run does not count; stop and report | AC1 |
| A gain just above the spread | the rule still applies; the text says how many cases it is | RAG-6.5.a |
| The eval fixtures with MMR on fail (they never ran) | stop and report; a fix is its own PR | RAG-6.6.a |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Previous best | Hybrid only | answered 2026-12-19 |
| 2 | One run or three of each? The scope doc says one | Three of each, as in 6.5.a and 6.6.a | answered 2026-12-19 |
