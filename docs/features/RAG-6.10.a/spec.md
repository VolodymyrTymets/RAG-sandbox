# RAG-6.10.a — evaluate corrective RAG: the loop's search in 3 runs per side, and 1 full run per side with answer scores

## Problem
RAG-6.10 built the corrective loop (ADR-148), off by default, and did not measure it. In its first real-model check the grader rejected 2 of 4 good
chunk sets (`docs/features/RAG-6.10/verification.md`). Nobody knows whether the loop finds more sources, or answers better, than the previous best,
and it changes when the chat refuses (P3).

## Goal / business value
Goal 2 of `docs/BUSINESS_MODEL.md`: a technique stays only if it beats the previous best. Corrective RAG is the one technique whose effect is on the
answer, so it is also the one that needs answer scores (scope doc, "Order").

## Scope
- In:
  - A `GraphSearcher` (eval code, `app/services/eval/`): it hands a question to the turn graph and returns the chunks the loop ends with (none for a
    "not found" turn), without waiting for an answer. The existing `RetrievalScorer` scores it unchanged.
  - A search-only eval module for it, `tests/eval/test_eval_graph_search.py`, run 3 times with `CHAT_CORRECTIVE=false` (control) and 3 times with
    `CHAT_CORRECTIVE=true`, plus a printed count of the 6 not-answerable questions that end with no chunk.
  - 1 full run (`tests/eval`, answer scores) with the loop off and 1 with it on, on the same code and day, recorded in `api/eval/scores.json` by
    the runs themselves (`EVAL_NEW_BASELINE`).
  - The result and verdict in `docs/EVALUATION.md`, `docs/features/RAG-6.10.a/verification.md` and ADR-148 ("Measured").
- **Out (explicit):**
  - Any change to the loop, the grader or reformulator prompts, `CHAT_CORRECTIVE_MAX_RETRIES` (2), setting defaults, the golden dataset or
    `baseline.json`. Tuning after seeing the result, or a second variant, is its own run (P2).
  - Making corrective RAG (or hybrid) the default: a new baseline, its own PR and ADR (ADR-133).
  - Three full runs per side, query rewriting (the golden dataset has no follow-ups), self-query, reranking, latency, Langfuse.
  - Why hybrid's scores move between runs.

## The previous best
Hybrid, no reranker (`RETRIEVAL_MODE=hybrid`, every other technique off), as in RAG-6.8.a and 6.9.a (asked, 2026-12-23). The control is run again on
this code, through the same graph with the loop off, so both sides share the distance cutoff `RETRIEVAL_MAX_DISTANCE` and differ by the loop only.

## Verdict rule, fixed before any run
Search (3 runs a side, through `GraphSearcher`): for recall@5 and MRR@5, **gain** = mean of the technique runs minus mean of the control runs;
**spread** = highest minus lowest of the control runs.
- **Kept** (recommended to turn on; the default stays off): at least one gain is larger than its spread, neither score fell by more than its
  spread, and in the full runs: no answer score fell by more than 0.05 (ADR-133's allowance) and the refused answerable cases did not rise by more
  than 1.
- **Mixed** (a search gain with a refusal or answer loss, or one score up and the other down, each beyond its spread): the maintainer decides.
- **Dropped** (setting stays, off): anything else.
- precision@5 is reported and does not decide (ADR-128). One full run per side shows a size, not a significance: the verdict text says so.

## Acceptance criteria
- [x] AC1 `GraphSearcher` returns the chunks of the accepted search, `[]` for a "not found" turn, does not wait for the answer (it sets
  `context.stop` and closes the stream at the first `ChunksEvent`, and a model held before its first piece is closed), counts the
  questions that end with no chunk (`unanswered`), and refuses a `k` other than the chat's `RETRIEVAL_TOP_K`; unit tests with the real compiled
  graph and fakes. That the answering model may still start for a moment is a cost, not a defect: R1 times it (graph changes are out of scope).
- [x] AC2 Six graph-search runs on one commit, 40 cases each; the header names `corrective (max 2 retries)` on the technique runs only.
- [x] AC3 One full run per side, each `1 passed`, recorded in `scores.json` with `corrective` and `EVAL_NEW_BASELINE`; judged and refused counts
  printed.
- [x] AC4 `verification.md` holds the commit, commands, headers, all scores, means, spread, miss lists, the cases that changed, the not-answerable
  count, durations, the verdict and what was not verified.
- [x] AC5 `EVALUATION.md` has the row in "What really works" and its "Wired, not measured" line replaced; ADR-148 has a "Measured" line.
- [x] AC6 `api/` outside `app/services/eval/` and `tests/` is unchanged, except the two run-written entries in `api/eval/scores.json`; run 0 and the frozen defaults hold (`test_baseline_frozen.py`).

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| The loop ends "not found" for an answerable case | `GraphSearcher` returns `[]`: a miss, rank none, the same as the chat's refusal | ADR-148, P3 |
| The grader or reformulator fails (Ollama down) | `ServiceUnavailableError` stops the run; it is repeated whole and the failure written down | ADR-148 |
| `k` is not the chat's `RETRIEVAL_TOP_K` | `GraphSearcher` raises: the graph returns the chat's chunks only | AC1 |
| A technique header lacks `corrective` | the run does not count; stop and report | AC2 |
| The newest `scores.json` entry is worse than the one before | the regression unit test would fail; both full runs carry `EVAL_NEW_BASELINE`, so each starts its own series | ADR-131, ADR-133 |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | What does "retrieval-only" measure for the loop | the chunks the loop ends with, through `GraphSearcher` (asked) | answered |
| 2 | Full runs per side | 1 (asked); the verdict says it is one sample | answered |
| 3 | Previous best | hybrid only (asked) | answered |
| 4 | Three search runs a side, not one | yes: hybrid alone moves between runs (RAG-6.5.a), a search run is about 10 minutes | assumed |
| 5 | Answer-score and refusal limits in the verdict | ADR-133's 0.05 and "refused no higher than +1" | yes: signing the plan confirms them; no run starts before |
| 6 | Both full runs written to `scores.json` | yes, as 6.1 and 6.2.a did | assumed |
