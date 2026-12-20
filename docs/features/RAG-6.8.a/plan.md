# RAG-6.8.a — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr · 2026-12-20

Spec: `docs/features/RAG-6.8.a/spec.md`. Pattern followed: `docs/features/RAG-6.7.a/plan.md` and `verification.md` (search module only,
three runs of each side, docs only).
No code changes. Size: S. Machine time: about 85 minutes for six runs (control about 8 minutes, measured in 6.7.a; technique about 20 minutes,
measured while wiring 6.8).

## Branch
`feat/RAG-6.8.a-eval-small-to-big` from `feat/RAG-6.8-small-to-big` (`89af4f7`, draft PR #47, not merged). Draft PR with base
`feat/RAG-6.8-small-to-big`, docs only; after #47 merges its base moves to `main` (a human merges). `dump.rdb` and `.serena/` stay out (C1, A6).

## Contract changes
- boundary: none.
- data: none. `scores.json`, `baseline.json`, the golden dataset and `openapi.json` are not touched. The development database is not used.
- generated output: none.

## Requirements (ordered)

### R1 — six runs, control and technique in turn (S)
- files: none in the repo; output is kept in the session scratchpad.
- layer: eval level (`api/tests/eval/`), run as it is.
- where: a separate worktree at `89af4f7`, with links to the main checkout's env files and corpus, so that other work cannot leak into a run.
- control:
  `RETRIEVAL_MODE=hybrid RETRIEVAL_RERANK=false RETRIEVAL_MULTI_QUERY=false RETRIEVAL_HYDE=false RETRIEVAL_SELF_QUERY=false RETRIEVAL_MMR=false RETRIEVAL_SMALL_TO_BIG=false uv --directory api run --group eval pytest tests/eval/test_eval_search.py -p no:cacheprovider`
- technique: the same with `RETRIEVAL_SMALL_TO_BIG=true CHILD_CHUNK_SIZE=300 CHILD_CHUNK_OVERLAP=50`.
- order: control, technique, control, technique, control, technique, one after another, so that a drift of the machine hits both sides. Never
  in parallel: two runs would share Ollama and 16 GB (P4) and could move each other's numbers.
- before: Docker up; Ollama has `bge-m3` and `qwen3:8b`; the corpus folder is there; the compose stack is stopped (`docker compose stop`,
  volumes kept) and started again after the runs if it was running before; nothing else heavy runs.
- test: each run is `1 passed`, 40 cases scored, 6 left out; the header says hybrid, no reranker, and names `small-to-big` only for the
  technique, whose log also says `child chunks: built`.
- executed how: the runs are the execution.
- on failure: stop and report. A code fix belongs on the 6.8 branch (PR #47), then all six runs start again.

### R2 — record the result and apply the verdict rule (S)
- files: `docs/features/RAG-6.8.a/verification.md` (new), `docs/EVALUATION.md` (row in "What really works" with means of search-only runs,
  one bullet under it, the "Built, not measured" line replaced), `docs/features/RAG-6.8.a/spec.md` (criteria ticked),
  `docs/decisions/ADR-145-small-to-big.md` (a "Measured" line with the result under "Revisit when"; the decision is not rewritten).
- layer: docs.
- "cases that changed" (AC2) means the cases that move in or out of the miss lists between control and technique runs; rank changes within the
  top 5 are not printed and go under "Not verified".
- test: `uv --directory api run pytest tests/unit/test_committed_scores.py` passes; `git diff --stat feat/RAG-6.8-small-to-big` lists only
  files under `docs/`.
- executed how: each number checked against the six printed reports.

## Docs to update in this PR
The four files of R2, with this plan and the spec. No architecture or glossary change.

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| Three runs do not separate the technique from the noise | the verdict rule says "dropped"; a small real effect is lost | the spread is written beside the means |
| A short sentence pulls its whole chunk up (seen live in 6.8) and pushes a source out of the top 5 | recall@5 or MRR@5 below hybrid | that is what R1 measures; the changed cases are named |
| #47 changes in review after the runs | the numbers describe code that was not merged | the measured commit is written in `verification.md`; rerun if search or build changed |
| A 20-minute run fails late (Ollama or memory) | 20 minutes lost, the order is broken | the log is checked after each run; a failed run is repeated in its place and recorded |

## Assumptions
- Search scores only; no full eval run, so nothing is added to `scores.json`.
- Child size and overlap are the defaults set in 6.8, chosen without looking at the golden dataset, so the dataset is not tuned on.
- The verdict is about hybrid with the vector leg on children; the keyword leg still ranks parents (ADR-145). It says nothing about `vector` mode.
