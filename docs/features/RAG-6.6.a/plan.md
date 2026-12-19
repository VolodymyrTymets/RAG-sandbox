# RAG-6.6.a — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr · 2026-12-19

Spec: `docs/features/RAG-6.6.a/spec.md`. Pattern followed: `docs/features/RAG-6.5.a/plan.md` and `verification.md` (search module only,
three runs of each side, docs only).
No code changes. Size: S. Machine time: about 1 hour for six runs (8 to 9 minutes each, estimated from 6.5.a and 6.6 R3).

## Branch
`feat/RAG-6.6.a-eval-self-query` from `main` (`3fe0b9c`). Draft PR with base `main`, docs only. `dump.rdb` and `.serena/` stay out (C1, A6).

## Contract changes
- boundary: none.
- data: none. `scores.json`, `baseline.json`, the golden dataset and `openapi.json` are not touched.
- generated output: none.

## Requirements (ordered)

### R1 — six runs, control and technique in turn (S)
- files: none in the repo; output is kept in the session scratchpad.
- layer: eval level (`api/tests/eval/`), run as it is.
- where: a separate worktree at `3fe0b9c`, with links to the main checkout's env files and corpus, so that other work cannot leak into a run.
- control:
  `RETRIEVAL_MODE=hybrid RETRIEVAL_RERANK=false RETRIEVAL_MULTI_QUERY=false RETRIEVAL_HYDE=false RETRIEVAL_SELF_QUERY=false uv --directory api run --group eval pytest tests/eval/test_eval_search.py -p no:cacheprovider`
- technique: the same with `RETRIEVAL_SELF_QUERY=true`.
- order: control, technique, control, technique, control, technique, one after another, so that a drift of the machine hits both sides.
- before: Docker up; Ollama has `bge-m3` and `qwen3:8b`; the corpus folder is there; the stack is down; nothing else heavy runs (P4).
- test: each run is `1 passed`, 40 cases scored, 6 left out; the header says hybrid, no reranker, and names self-query only for the technique.
- executed how: the runs are the execution.
- on failure: stop and report. The self-query eval fixture has never run. A code fix is its own PR from `main`, then all six runs start again.

### R2 — record the result and apply the verdict rule (S)
- files: `docs/features/RAG-6.6.a/verification.md` (new), `docs/EVALUATION.md` (row in "What really works" with means of search-only runs,
  one bullet under it, the "built, **not measured**" line replaced), `docs/features/RAG-6.6.a/spec.md` (criteria ticked),
  `docs/decisions/ADR-143-self-query-section-filter.md` (the "Not yet measured" line gets the result; the decision is not rewritten).
- layer: docs.
- test: `uv --directory api run pytest tests/unit/test_committed_scores.py` passes; `git diff --stat main` lists only files under `docs/`.
- executed how: each number checked against the six printed reports.

## Docs to update in this PR
The four files of R2, with this plan and the spec. No architecture or glossary change.

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| Three runs do not separate self-query from the noise | the verdict rule says "dropped"; a small real effect is lost | the spread is written beside the means |
| A wrong section pick pushes unfiltered ranks 4 and 5 out (ADR-143) | scores below hybrid | that is what R1 measures; the changed cases are named |
| The machine swaps and a model call times out | a run fails after minutes | stack down, `ollama ps` before the first run |
| The golden dataset has no root-file or section labels, so a miss is not explained | the verdict has no cause | said under "Not verified"; no cause is guessed |

## Assumptions
- The previous best is hybrid without reranking.
- Search scores only; no full eval run, so nothing is added to `scores.json`.
- R0 of RAG-6.6 picked sections for 10 sample questions, none from the golden dataset, so the dataset is not tuned on.
