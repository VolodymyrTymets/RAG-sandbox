# RAG-6.8.a — evaluate small-to-big

## Problem
RAG-6.8 built small-to-big (ADR-145), off by default, and did not measure it. Nobody knows whether matching small children finds more sources
than the previous best.

## Goal / business value
Goal 2 of `docs/BUSINESS_MODEL.md`: a technique stays only if it beats the previous best.

## Scope
- In: three search-only runs of hybrid + small-to-big (children of 300 characters, 50 overlap) on the golden dataset and three of hybrid alone
  on the same code as the control; the result and the verdict in `docs/EVALUATION.md` and `docs/features/RAG-6.8.a/verification.md`.
- **Out (explicit):**
  - Answer scores, the refused-case count and latency of a chat request. Small-to-big orders parents by their children but judges them by their
    own distance (ADR-145), so the "not found" behaviour can change and is not measured.
  - Any change to code, setting defaults, child size, overlap, the golden dataset, `scores.json` or `baseline.json`.
  - Tuning after seeing the result, or a second variant (another child size, `vector` mode, with self-query or reranking): each is its own run (P2).
  - Finding out why hybrid's scores move between runs.
  - Making hybrid or small-to-big the default.

## The previous best
Hybrid, no reranker, as in RAG-6.7.a (maintainer, 2026-12-20). Self-query's narrow gain is not carried in, reranking stays off, multi-query,
HyDE and MMR are dropped, query rewriting is scored on another dataset. The control is run again on today's code: RAG-6.8 made the vector leg of
the hybrid search replaceable.

## Verdict rule, fixed before any run (the rule of RAG-6.5.a to 6.7.a)
For recall@5 and MRR@5: **gain** = mean of the three technique runs minus mean of the three control runs; **spread** = highest minus lowest of
the three control runs.
- **Kept** (setting stays, off by default): at least one gain is larger than its spread, and neither score fell by more than its spread.
- **Mixed** (one rose and the other fell, each by more than its spread): the maintainer decides.
- **Dropped** (setting stays, off): anything else.
- precision@5 is reported and does not decide (ADR-128). Children return each parent once, so it cannot rise by repeating a source.

## Acceptance criteria
- [ ] AC1 Three hybrid runs and three hybrid + small-to-big runs on one commit, each scoring 40 answerable cases; the technique's header names
  `small-to-big` and its log says the children were built, the control's do neither.
- [ ] AC2 `verification.md` holds the commit, commands, headers, all scores, means, spread, miss lists, the cases that changed, durations,
  the verdict and what was not verified.
- [ ] AC3 `EVALUATION.md` has the small-to-big row in "What really works" and its "Built, not measured" line replaced.
- [ ] AC4 `api/` is unchanged against the 6.8 branch, `api/eval/` included.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| A model or database call fails | the run fails and is reported; no case is retried alone, the run is repeated whole and the failure is written down | ADR-145, RAG-6.7.a |
| A technique header does not name `small-to-big` | the run does not count; stop and report | AC1 |
| A gain just above the spread | the rule still applies; the text says how many cases it is | RAG-6.5.a |
| Review of PR #47 changes `api/` after the runs | the numbers hold for the measured commit only; rerun if the search or the child build changed | this spec |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Previous best | Hybrid only | answered 2026-12-20 |
| 2 | One run or three of each? The scope doc says one | Three of each | answered 2026-12-20 |
| 3 | Wait for PR #47 or stack on its branch | Stack on it | answered 2026-12-20 |
