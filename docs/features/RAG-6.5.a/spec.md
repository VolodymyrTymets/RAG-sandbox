# RAG-6.5.a — evaluate HyDE

## Problem
RAG-6.5 built HyDE (ADR-142), off by default, and did not measure it. Goal 2 of `docs/BUSINESS_MODEL.md`: a technique stays only if it beats
the previous best. Scope breakdown: "Evaluate HyDE: retrieval-only run, 1 run, compared with the previous best". The first control run showed that one run cannot
decide for hybrid, so the maintainer chose three of each (2026-12-19).

## Scope
- In: three retrieval-only runs of hybrid + HyDE on the golden dataset and three of hybrid alone on the same code as the control; the result and
  the verdict in `docs/EVALUATION.md` and `docs/features/RAG-6.5.a/verification.md`.
- Out:
  - Answer scores, the refused-case count and latency under Langfuse.
  - Any change to code, settings defaults, the HyDE prompt, `PASSAGE_LIMIT`, the golden dataset, `scores.json` or `baseline.json`.
  - Tuning HyDE after seeing the result, or a second HyDE variant (replace instead of fuse, HyDE with reranking): each is its own run (P2).
  - Making hybrid or HyDE the default.

## The previous best
Hybrid, no reranker (`scores.json`, commit `e2f5f5a`): recall@5 0.8750, MRR@5 0.6854, precision@5 0.1750. Reranking is measured better on
ranking but stays off (maintainer decision 2026-12-18); multi-query is dropped; query rewriting is scored on another dataset.

## Verdict rule, fixed before any HyDE run
For recall@5 and MRR@5: **gain** = mean of the three HyDE runs minus mean of the three hybrid runs; **spread** = highest minus lowest of the
three hybrid runs.
- **Kept** (setting stays, off by default): at least one gain is larger than its spread, and neither score fell by more than its spread.
- **Mixed** (one rose and the other fell, each by more than its spread): the maintainer decides.
- **Dropped** (setting stays, off): anything else.
- precision@5 is reported; with one source per case it follows recall@5 (ADR-128).

## Acceptance criteria
- [x] Three hybrid runs and three hybrid + HyDE runs on the same code, each scoring 40 answerable cases, each header naming its technique.
- [x] `verification.md` holds the commands, headers, all scores, means, spread, miss lists, the cases that changed, durations and what was
  not verified.
- [x] `EVALUATION.md` has the HyDE row in "What really works", its "not measured" line replaced, and the note on hybrid's run-to-run movement.
- [x] `api/eval/` is unchanged.

## Edge cases
- The chat model fails to write a passage: the search raises (no fallback), the run fails and is reported; it is not retried case by case.
- A gain just above the spread: the rule still applies, and the text says how many cases it is.

## Open questions, with the assumed answer
| # | Question | Assumed | Blocking |
|---|----------|---------|----------|
| 1 | Own PR or added to #41? | Own draft PR, stacked on `feat/RAG-6.5-hyde` (the 6.5 spec says a separate PR) | no |
| 2 | Why do hybrid's scores move? | Not looked into here. A guess, untested: each run builds a new approximate (HNSW) index | no |
