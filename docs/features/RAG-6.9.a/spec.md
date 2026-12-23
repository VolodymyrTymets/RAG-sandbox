# RAG-6.9.a — evaluate contextual retrieval

## Problem
RAG-6.9 built contextual retrieval (ADR-146), off by default, and did not measure it. Its one wiring run was on `vector` mode and is not a result.
Nobody knows whether reading each chunk with its written context finds more sources than the previous best.

## Goal / business value
Goal 2 of `docs/BUSINESS_MODEL.md`: a technique stays only if it beats the previous best.

## Scope
- In: three search-only runs of hybrid + contextual retrieval on the golden dataset and three of hybrid alone on the same code as the control;
  the result and the verdict in `docs/EVALUATION.md`, `docs/features/RAG-6.9.a/verification.md` and ADR-146 ("Measured").
- **Out (explicit):**
  - Answer scores, the refused-case count and latency of a chat request. Contextual retrieval orders chunks by their contextual text but judges
    them by their own distance (ADR-146), so the "not found" behaviour is not expected to change; it is not measured.
  - Any change to code, setting defaults, the context prompt, window or model, the golden dataset, `scores.json` or `baseline.json`. The contexts
    are the ones built in RAG-6.9, not rewritten.
  - Tuning after seeing the result, or a second variant (`vector` mode, with self-query or reranking, only one of the two rankings contextual):
    each is its own run (P2).
  - Finding out why hybrid's scores move between runs.
  - Making hybrid or contextual retrieval the default.

## The previous best
Hybrid, no reranker, as in RAG-6.8.a (maintainer, 2026-12-20). Self-query's narrow gain is not carried in, reranking stays off, multi-query, HyDE,
MMR and small-to-big are dropped, query rewriting is scored on another dataset. The control is run again on this code, the same day.

## Verdict rule, fixed before any run (the rule of RAG-6.5.a to 6.8.a)
For recall@5 and MRR@5: **gain** = mean of the three technique runs minus mean of the three control runs; **spread** = highest minus lowest of
the three control runs.
- **Kept** (setting stays, off by default): at least one gain is larger than its spread, and neither score fell by more than its spread.
- **Mixed** (one rose and the other fell, each by more than its spread): the maintainer decides.
- **Dropped** (setting stays, off): anything else.
- precision@5 is reported and does not decide (ADR-128).

## Acceptance criteria
- [ ] AC1 Three hybrid runs and three hybrid + contextual runs on one commit, each scoring 40 answerable cases; the technique's header names
  `contextual (prompt 1)` and its log says `0 contexts written by the model, 6489 from the cache`; the control's header and log do neither.
- [ ] AC2 `verification.md` holds the commit, commands, headers, all scores, means, spread, miss lists, the cases that changed, durations,
  the verdict and what was not verified.
- [ ] AC3 `EVALUATION.md` has the contextual row in "What really works" and its "Built, not measured" line replaced; ADR-146 has a "Measured" line.
- [ ] AC4 `api/` is unchanged against the 6.9 branch, `api/eval/` included.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| The context cache is missing in the run's checkout | the eval build stops naming `--build-contextual-chunks`; the run does not count (the cache is git-ignored: the worktree links to it) | ADR-146 |
| A technique header does not name `contextual` | the run does not count; stop and report | AC1 |
| A model or database call fails | the run is repeated whole and the failure written down | ADR-145, RAG-6.7.a |
| A gain just above the spread | the rule still applies; the text says how many cases it is | RAG-6.5.a |
| Review of PR #49 changes `api/` after the runs | the numbers hold for the measured commit only; rerun if search or build changed | this spec |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Previous best | Hybrid only (as in 6.8.a) | assumed |
| 2 | One run or three of each? The scope doc says one | Three of each, because hybrid alone moves between runs | assumed, as in 6.5.a to 6.8.a |
| 3 | Wait for PR #49 or stack on its branch | Stack on it (asked) | answered |
