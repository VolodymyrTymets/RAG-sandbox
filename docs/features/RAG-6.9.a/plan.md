# RAG-6.9.a — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr · 2026-12-23

Spec: `docs/features/RAG-6.9.a/spec.md`. Pattern followed: `docs/features/RAG-6.8.a/plan.md` and `verification.md` (search module only,
three runs of each side, docs only).
No code changes. Size: S. Machine time: about 80 minutes for six runs (control about 8.5 minutes, measured in 6.8.a; technique about 17 minutes,
measured in the wiring run of 6.9: 8 minutes of ingestion and 9 of building `chunk_contexts` from the cache).

## Branch
`feat/RAG-6.9.a-eval-contextual-retrieval` from `feat/RAG-6.9-contextual-retrieval` (`c27a879`, draft PR #49, not merged). Draft PR with base
`feat/RAG-6.9-contextual-retrieval`, docs only; after #49 merges its base moves to `main` (a human merges). `dump.rdb` and `.serena/` stay out.

## Contract changes
- boundary: none.
- data: none. `scores.json`, `baseline.json`, the golden dataset and `openapi.json` are not touched. The development database is not used.
- generated output: none.

## Requirements (ordered)

### R1 — six runs, control and technique in turn (S)
- files: none in the repo; output is kept in the session scratchpad.
- layer: eval level (`api/tests/eval/`), run as it is.
- where: a separate worktree at `c27a879`, with links to the main checkout's env files and to `api/assets` (the corpus and the git-ignored
  context cache `api/assets/contexts/contexts.jsonl`), so that other work cannot leak into a run. The cache is read only; a run writes nothing
  to it, because every key is there (the wiring run wrote 0 contexts).
- control:
  `RETRIEVAL_MODE=hybrid RETRIEVAL_RERANK=false RETRIEVAL_MULTI_QUERY=false RETRIEVAL_HYDE=false RETRIEVAL_SELF_QUERY=false RETRIEVAL_MMR=false RETRIEVAL_SMALL_TO_BIG=false RETRIEVAL_CONTEXTUAL=false uv --directory api run --group eval pytest tests/eval/test_eval_search.py -p no:cacheprovider -s`
- technique: the same with `RETRIEVAL_CONTEXTUAL=true`. Both arms use `-s`, so the build summary (printed to stdout) is in the log.
- order: control, technique, control, technique, control, technique, one after another, so that a drift of the machine hits both sides. Never
  in parallel: two runs would share Ollama and 16 GB (P4) and could move each other's numbers.
- before: Docker up; Ollama has `bge-m3` (the run needs no `qwen3:8b`); the corpus folder and the cache are there; the compose stack is stopped
  (`docker compose stop`, volumes kept) and started again after the runs if it was running before; nothing else heavy runs.
- test: each run is `1 passed`, 40 cases scored, 6 left out; the header says hybrid, no reranker, and `contextual (prompt 1)` only for the
  technique, whose log also says `built 6489 contextual chunks: 0 contexts written by the model, 6489 from the cache`.
- executed how: the runs are the execution.
- on failure: stop and report. A code fix belongs on the 6.9 branch (PR #49), then all six runs start again.

### R2 — record the result and apply the verdict rule (S)
- files: `docs/features/RAG-6.9.a/verification.md` (new), `docs/EVALUATION.md` (row in "What really works" with means of search-only runs,
  one bullet under it, the "Built, **not measured**" line replaced), `docs/features/RAG-6.9.a/spec.md` (criteria ticked),
  `docs/decisions/ADR-146-contextual-retrieval.md` (a "Measured" line under "Revisit when"; the decision is not rewritten).
- layer: docs.
- "cases that changed" (AC2) means the cases that move in or out of the miss lists between control and technique runs; rank changes within the
  top 5 are not printed and go under "Not verified".
- test: `uv --directory api run pytest tests/unit/test_committed_scores.py` passes; `git diff --stat feat/RAG-6.9-contextual-retrieval` lists
  only files under `docs/`.
- executed how: each number checked against the six printed reports.

## Docs to update in this PR
The four files of R2, with this plan and the spec. No architecture or glossary change.

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| Three runs do not separate the technique from the noise (hybrid's spread is up to 0.03 to 0.04) | the verdict rule says "dropped"; a small real effect is lost | the spread is written beside the means |
| A context reads like its neighbours (the same file, the same words) and pulls siblings into the top 5, as small-to-big did | recall@5 or MRR@5 below hybrid | that is what R1 measures; the changed cases are named |
| The contexts were written by `qwen3:8b` shown the whole file, which also holds each golden excerpt; the technique is not blind to the dataset | a gain may be partly that; the eval cannot tell | stated in the verdict; no question text reached the model |
| #49 changes in review after the runs | the numbers describe code that was not merged | the measured commit is written in `verification.md`; rerun if search or build changed |
| A 17-minute run fails late (Ollama or memory) | time lost, the order is broken | the log is checked after each run; a failed run is repeated in its place and recorded |

## Assumptions
- Search scores only; no full eval run, so nothing is added to `scores.json`.
- The contexts, prompt, window and model are those of RAG-6.9, chosen before looking at the golden dataset, so the dataset is not tuned on.
- The verdict is about hybrid with both rankings contextual (ADR-146). It says nothing about `vector` mode or about one ranking alone.
