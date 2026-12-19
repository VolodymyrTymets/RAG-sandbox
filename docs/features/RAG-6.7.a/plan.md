# RAG-6.7.a — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr · 2026-12-19

Spec: `docs/features/RAG-6.7.a/spec.md`. Pattern followed: `docs/features/RAG-6.6.a/plan.md` and `verification.md` (search module only,
three runs of each side, docs only).
No code changes. Size: S. Machine time: about 50 minutes for six runs (8 to 9 minutes each, measured in 6.6.a).

## Branch
`feat/RAG-6.7.a-eval-mmr` from `main` (`70db945`). Draft PR with base `main`, docs only. `dump.rdb` and `.serena/` stay out (C1, A6).

## Contract changes
- boundary: none.
- data: none. `scores.json`, `baseline.json`, the golden dataset and `openapi.json` are not touched.
- generated output: none.

## Requirements (ordered)

### R1 — six runs, control and technique in turn (S)
- files: none in the repo; output is kept in the session scratchpad.
- layer: eval level (`api/tests/eval/`), run as it is.
- where: a separate worktree at `70db945`, with links to the main checkout's env files and corpus, so that other work cannot leak into a run.
- control:
  `RETRIEVAL_MODE=hybrid RETRIEVAL_RERANK=false RETRIEVAL_MULTI_QUERY=false RETRIEVAL_HYDE=false RETRIEVAL_SELF_QUERY=false RETRIEVAL_MMR=false uv --directory api run --group eval pytest tests/eval/test_eval_search.py -p no:cacheprovider`
- technique: the same with `RETRIEVAL_MMR=true RETRIEVAL_MMR_LAMBDA=0.5 RETRIEVAL_MMR_CANDIDATES=20`.
- order: control, technique, control, technique, control, technique, one after another, so that a drift of the machine hits both sides.
- before: Docker up; Ollama has `bge-m3` and `qwen3:8b`; the corpus folder is there; the compose stack is stopped (`docker compose stop`,
  volumes kept) and started again after the runs; nothing else heavy runs (P4).
- test: each run is `1 passed`, 40 cases scored, 6 left out; the header says hybrid, no reranker, and names MMR only for the technique.
- executed how: the runs are the execution.
- on failure: stop and report. The MMR eval wiring has never run. A code fix is its own PR from `main`, then all six runs start again.

### R2 — record the result and apply the verdict rule (S)
- files: `docs/features/RAG-6.7.a/verification.md` (new), `docs/EVALUATION.md` (row in "What really works" with means of search-only runs,
  one bullet under it, the "Built, not measured" line replaced), `docs/features/RAG-6.7.a/spec.md` (criteria ticked),
  `docs/decisions/ADR-144-mmr.md` (a "Measured" line with the result under "Revisit when"; the decision is not rewritten).
- layer: docs.
- "cases that changed" (AC2) means the cases that move in or out of the miss lists between control and MMR runs; rank changes within the
  top 5 are not printed and go under "Not verified".
- test: `uv --directory api run pytest tests/unit/test_committed_scores.py` passes; `git diff --stat main` lists only files under `docs/`.
- executed how: each number checked against the six printed reports.

## Docs to update in this PR
The four files of R2, with this plan and the spec. No architecture or glossary change.

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| λ 0.5 drops a near copy that held a case's excerpt | recall@5 or MRR@5 below hybrid | that is what R1 measures; the changed cases are named |
| Three runs do not separate MMR from the noise | the verdict rule says "dropped"; a small real effect is lost | the spread is written beside the means |
| The eval does not pass the MMR settings to the search | six runs of hybrid against hybrid | the header of the first technique run is checked before the next starts |
| The reports list misses only | which cases changed rank is not known | said under "Not verified"; no cause is guessed |

## Assumptions
- Search scores only; no full eval run, so nothing is added to `scores.json`.
- The first chunk of the pool is always kept (ADR-144), so a case found at rank 1 stays at rank 1; only ranks 2 to 5 and the misses can move.
- R0 of RAG-6.7 chose λ on 5 sample questions, none from the golden dataset, so the dataset is not tuned on.
