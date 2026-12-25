# RAG-6.11.a — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr · 2026-12-25

Spec: `docs/features/RAG-6.11.a/spec.md`. Pattern followed: `docs/features/RAG-6.9.a/plan.md` and `verification.md` (a technique that needs a
side store built from a git-ignored cache; search module only, three runs of each side, docs only).
No code changes. Size: S. Machine time: about 1 hour for six runs (control about 8.5 minutes, measured in 6.9.a; technique about 10 minutes,
measured in the wiring run of 6.11: 8 minutes of ingestion, 20 s to build the graph from the cache, then 40 searches with one model call each).

## Branch
`feat/RAG-6.11.a-eval-graphrag` from `feat/RAG-6.11-graphrag` (`376929d`, draft PR #55, not merged). Draft PR with base
`feat/RAG-6.11-graphrag`, docs only; after #55 merges its base moves to `main` (a human merges). `dump.rdb` and `.serena/` stay out.

## Contract changes
- boundary: none.
- data: none. `scores.json`, `baseline.json`, the golden dataset, the entity cache and `openapi.json` are not touched. The development database
  and the development Neo4j are not used (the eval starts its own database and its own Neo4j).
- generated output: none.

## Requirements (ordered)

### R1 — six runs, control and technique in turn (S)
- files: none in the repo; output is kept in the session scratchpad.
- layer: eval level (`api/tests/eval/`), run as it is.
- where: a separate worktree at `376929d`, with links to the main checkout's env files and to `api/assets` (the corpus and the git-ignored
  entity cache `api/assets/graph/entities.jsonl`), so that other work cannot leak into a run. The cache is read only: the eval build never asks
  the model (a miss fails the run).
- control:
  `RETRIEVAL_MODE=hybrid RETRIEVAL_RERANK=false RETRIEVAL_MULTI_QUERY=false RETRIEVAL_HYDE=false RETRIEVAL_SELF_QUERY=false RETRIEVAL_MMR=false RETRIEVAL_SMALL_TO_BIG=false RETRIEVAL_CONTEXTUAL=false RETRIEVAL_GRAPH=false uv --directory api run --group eval pytest tests/eval/test_eval_search.py -p no:cacheprovider -s`
- technique: the same with `RETRIEVAL_GRAPH=true NEO4J_URI=bolt://localhost:7687 NEO4J_PASSWORD=<throwaway>` (the settings validator wants them; the run
  swaps in its container's). Both arms use `-s`, so the build summary is in the log.
- order: control, technique, control, technique, control, technique, one after another, so that a drift of the machine hits both sides. Never
  in parallel: two runs would share Ollama and 16 GB (P4) and could move each other's numbers.
- before: Docker up; Ollama has `bge-m3` and `qwen3:8b` (the technique asks it for the question's entities; the control needs only `bge-m3`);
  the corpus folder and the cache are there; the compose stack, the development Neo4j included, is stopped (`docker compose --profile graph stop`,
  volumes kept) and started again after the runs if it was running before; nothing else heavy runs.
- test: each run is `1 passed`, 40 cases scored, 6 left out; the header says hybrid, no reranker, and `graph (prompt 1)` only for the technique,
  whose log also says `graph: built, 6489 chunks, 0 left out as failed`.
- executed how: the runs are the execution.
- on failure: stop and report. A code fix belongs on the 6.11 branch (PR #55), then all six runs start again.

### R2 — record the result and apply the verdict rule (S)
- files: `docs/features/RAG-6.11.a/verification.md` (new), `docs/EVALUATION.md` (a row in "What really works" with means of search-only runs,
  one bullet under it; the whole GraphRAG bullet under "Techniques wired and first measured" rewritten: "Built, not measured" replaced by the
  verdict, the cap stated as 60 as kept by the maintainer, the wiring-run sentences dropped as out of date), `docs/features/RAG-6.11.a/spec.md` (criteria ticked),
  `docs/decisions/ADR-149-graphrag.md` (a "Measured" line under "Revisit when"; the decision is not rewritten).
- layer: docs.
- "cases that changed" (AC2) means the cases that move in or out of the miss lists between control and technique runs; rank changes within the
  top 5 are not printed and go under "Not verified".
- the extra search time per question is read from the progress lines and written beside the verdict (it is not part of the rule).
- test: `uv --directory api run pytest tests/unit/test_committed_scores.py` passes; `git diff --stat feat/RAG-6.11-graphrag` lists only files
  under `docs/`.
- executed how: each number checked against the six printed reports.

## Docs to update in this PR
The four files of R2, with this plan and the spec. No architecture or glossary change.

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| Three runs do not separate the technique from the noise (hybrid's spread is up to 0.05 on recall@5) | the verdict rule says "dropped"; a small real effect is lost | the spread is written beside the means |
| The graph leg adds many chunks the question's entities share ("guard", "request"), and at cap 60 two sample questions had 25 and 45 chunks tied at the top | recall@5 or MRR@5 below hybrid, the way small-to-big and contextual retrieval lost cases | that is what R1 measures; the changed cases are named; the cap is not tuned (maintainer kept 60) |
| The graph was built from chunk text that also holds each golden excerpt; the technique is not blind to the dataset | a gain may be partly that; the eval cannot tell | stated in the verdict; no question text reached the extraction |
| A technique run fails late (Ollama, Neo4j container or memory: Ollama with two models, a database and a Neo4j on 16 GB) | time lost, the order is broken | the log is checked after each run; a failed run is repeated in its place and recorded |
| #55 changes in review after the runs | the numbers describe code that was not merged | the measured commit is written in `verification.md`; rerun if search or the build changed |

## Assumptions
- Search scores only; no full eval run, so nothing is added to `scores.json`.
- The prompt, depth, cap and model are those of RAG-6.11, chosen before looking at the golden dataset (the cap was read on the 5 RAG-3.6 sample
  questions only), so the dataset is not tuned on.
- The verdict is about hybrid with the graph leg fused by RRF (ADR-149). It says nothing about `vector` mode, another cap or depth 2.
