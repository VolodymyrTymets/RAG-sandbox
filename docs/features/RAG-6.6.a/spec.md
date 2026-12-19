# RAG-6.6.a — evaluate self-query

## Problem
RAG-6.6 built the self-query section filter (ADR-143), off by default, and did not measure it. Nobody knows whether it finds more sources
than the previous best.

## Goal / business value
Goal 2 of `docs/BUSINESS_MODEL.md`: a technique stays only if it beats the previous best.

## Scope
- In: three search-only runs of hybrid + self-query on the golden dataset and three of hybrid alone on the same code as the control; the
  result and the verdict in `docs/EVALUATION.md` and `docs/features/RAG-6.6.a/verification.md`.
- **Out (explicit):**
  - Answer scores, the refused-case count and latency of a chat request.
  - Any change to code, setting defaults, the extractor prompt, the fusion, the golden dataset, `scores.json` or `baseline.json`.
  - Tuning self-query after seeing the result, or a second variant (hard filter, another pool, with reranking): each is its own run (P2).
  - Finding out why hybrid's scores move between runs.
  - Making hybrid or self-query the default.

## The previous best
Hybrid, no reranker. Reranking is measured better on ranking but stays off (maintainer, 2026-12-18); multi-query and HyDE are dropped; query
rewriting is scored on another dataset. The control is run again on today's code, because RAG-6.6 changed the first-stage search.

## Verdict rule, fixed before any run (the rule of RAG-6.5.a)
For recall@5 and MRR@5: **gain** = mean of the three self-query runs minus mean of the three control runs; **spread** = highest minus lowest
of the three control runs.
- **Kept** (setting stays, off by default): at least one gain is larger than its spread, and neither score fell by more than its spread.
- **Mixed** (one rose and the other fell, each by more than its spread): the maintainer decides.
- **Dropped** (setting stays, off): anything else.
- precision@5 is reported; with one source per case it follows recall@5 (ADR-128).

## Acceptance criteria
- [x] AC1 Three hybrid runs and three hybrid + self-query runs on one commit, each scoring 40 answerable cases; the technique's header names
  self-query, the control's does not.
- [x] AC2 `verification.md` holds the commit, commands, headers, all scores, means, spread, miss lists, the cases that changed, durations,
  the verdict and what was not verified.
- [x] AC3 `EVALUATION.md` has the self-query row in "What really works" and its "not measured" line replaced.
- [x] AC4 `api/` is unchanged, `api/eval/` included.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| The model does not answer or its reply is unusable | the search raises (no fallback), the run fails and is reported; no case is retried alone | ADR-143 |
| A gain just above the spread | the rule still applies; the text says how many cases it is | RAG-6.5.a |
| The eval fixtures for self-query fail (they never ran) | stop and report; a fix is its own PR | assumption |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | One run or three of each? | Three, as in RAG-6.5.a: hybrid's scores move between runs | at plan approval |
| 2 | Does the scope breakdown ask for more (answer scores)? | No. The Doc could not be read from this session (access refused); `EVALUATION.md` and the 6.5.a shape were used | at plan approval |
