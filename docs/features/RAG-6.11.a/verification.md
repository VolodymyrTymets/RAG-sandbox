# RAG-6.11.a — evaluate GraphRAG: retrieval only, 3 runs, against hybrid

Recorded 2026-12-25. Verdict: **GraphRAG is dropped** (the setting stays, off). MRR@5 fell by more than hybrid's spread in every one of the
three pairs and nothing rose; recall@5 fell by exactly hybrid's spread. The numbers are copied from the reports the runs printed; nothing was
written to `api/eval/scores.json`.

## How
Code: `376929d` (the 6.11 branch, draft PR #55), in a separate worktree (`git worktree`, detached) with links to the main checkout's env files and
to `api/assets` (corpus and the git-ignored entity cache; `git status` there showed only that link after the runs). The compose stack, the
development Neo4j included, was stopped during the runs (`docker compose --profile graph stop`, volumes kept). The six runs ran one after
another from one script, control and technique in turn, each with `-s`.

```
RETRIEVAL_MODE=hybrid RETRIEVAL_RERANK=false RETRIEVAL_MULTI_QUERY=false RETRIEVAL_HYDE=false RETRIEVAL_SELF_QUERY=false RETRIEVAL_MMR=false RETRIEVAL_SMALL_TO_BIG=false RETRIEVAL_CONTEXTUAL=false RETRIEVAL_GRAPH=false uv --directory api run --group eval pytest tests/eval/test_eval_search.py -p no:cacheprovider -s
```
The technique is the same command with `RETRIEVAL_GRAPH=true NEO4J_URI=bolt://localhost:7687 NEO4J_PASSWORD=<throwaway>` (the settings validator
wants them; the run replaces them with its own container's).

Header of every run: `k=5`, `chunk_size=1000 chunk_overlap=200`, `stored 193 documents, 6489 chunks`, `corpus digest 74f4474ddc44`,
`retrieval hybrid · rrf_k=60 candidates=20 · no reranker`, and `· graph (prompt 1)` on the technique runs only, whose logs also say
`graph: a disposable Neo4j for this run` and `graph: built, 6489 chunks, 0 left out as failed`. 40 cases scored, 6 left out; each run
`1 passed`, exit 0.

## Runs
Time is the wall clock of the whole command. Search is the time the 40 searches took (46 cases are read, 6 are not searched), from the
progress lines.

| Order | Run | recall@5 | MRR@5 | precision@5 | Not found in the top 5 | Time | Search |
|-------|-----|----------|-------|-------------|------------------------|------|--------|
| 1 | control 1 | 0.8500 | 0.6792 | 0.1700 | q003 q005 q017 q020 q030 q040 | 8m30s | 3.3 s |
| 2 | graph 1 | 0.8500 | 0.6158 | 0.1700 | q003 q005 q017 q020 q030 q040 | 9m50s | 73.5 s |
| 3 | control 2 | 0.8500 | 0.6438 | 0.1700 | q003 q005 q017 q020 q030 q040 | 8m22s | 3.2 s |
| 4 | graph 2 | 0.8000 | 0.5725 | 0.1600 | q003 q005 q016 q017 q020 q024 q030 q040 | 9m56s | 73.0 s |
| 5 | control 3 | 0.8750 | 0.6663 | 0.1750 | q003 q005 q017 q020 q030 | 8m24s | 3.3 s |
| 6 | graph 3 | 0.8500 | 0.5858 | 0.1700 | q003 q005 q017 q020 q030 q040 | 9m57s | 72.8 s |

(Times of the whole command, from the driver script: 510, 590, 502, 596, 504 and 597 seconds; the test itself reported 8m10s to 8m21s for the
controls and 9m48s to 9m54s for the technique.) Building the graph from the cache took 19 to 20 s of each technique run.

## Verdict (rule fixed in `spec.md` before the first run)
| | hybrid, mean of 3 | hybrid spread | hybrid + graph, mean of 3 | gain |
|---|---|---|---|---|
| recall@5 | 0.8583 | 0.0250 | 0.8333 | -0.0250 |
| MRR@5 | 0.6631 | 0.0354 | 0.5914 | -0.0717 |
| precision@5 | 0.1717 | 0.0050 | 0.1667 | -0.0050 |

No gain is larger than its spread, so it is not **kept**. Nothing rose, so it is not **mixed**. It is **dropped**. MRR@5 fell by twice its spread
and was lower than the control in every pair (0.6792 to 0.6158, 0.6438 to 0.5725, 0.6663 to 0.5858); the lowest control (0.6438) is above
the highest graph run (0.6158). The recall@5 drop equals the spread: it is not "more than" it, and it is not what decides.

## Cases that changed
- **Lost in all three graph runs and in no control run:** none. **Gained in all three and in no control run:** none.
- q016 and q024 were missed in graph run 2 only; q040 was found in control run 3 and missed in every graph run. In recall terms the graph leg
  moved no case for good. Most of the MRR@5 loss is in the order, which the reports do not print: the graph runs missed 20 cases in total
  against 17 for the controls, and three extra misses explain at most 3/120 = 0.025 of the 0.0717 drop; pair 1 has the same misses on both sides
  and still fell 0.0634.
- The misses of hybrid stay missed (q003, q005, q017, q020, q030 in all six runs, q040 in five of six): no case missed by all three
  controls was found by a graph run. No cause was looked into.
- The control's spread on the same day and code is recall@5 0.8500 to 0.8750 and MRR@5 0.6438 to 0.6792; the graph runs' MRR@5 (0.5725 to
  0.6158) lie below all of it.

## Cost
Each search asks the chat model for the question's entities and Neo4j for the chunks: the 40 searches took 72.8 to 73.5 s against 3.2 to 3.3 s,
about 1.8 s more per question (the technique is not judged on it; the rule does not use it). A run needs the host Ollama to hold `qwen3:8b` and
`bge-m3` together, and a Neo4j container beside Postgres (about 1 GiB resident, measured on the development graph in RAG-6.11, not in these runs) (P4).

## Not verified
- Rank changes within the top 5, which the reports do not print, and which chunks the graph leg put into the top 5.
- Answer scores, the refused-case count and latency of a chat request.
- Whether another cap (`GRAPH_MAX_ENTITY_CHUNKS`, 60 kept by the maintainer), depth 2, another extraction prompt, `vector` mode, or the graph
  leg with reranking would do better (each its own run, P2). At cap 60 two of the five sample questions had 45 and 25 chunks tied at the top
  (`docs/features/RAG-6.11/verification.md`); whether those ties matter was not tested.
- The graph was built from the chunk text, which holds each golden excerpt; the eval cannot tell if that helped. No question text reached the
  extraction.
- The numbers hold for `376929d`; PR #55 may change after review. The logs do not record the commit: the worktree was at `376929d` (detached, only the
  `api/assets` link untracked).

## Checks of the plan's R2 (AC4)
- `uv --directory api run pytest tests/unit/test_committed_scores.py`: `2 passed`.
- `git diff --stat feat/RAG-6.11-graphrag`: five files, all under `docs/` (`EVALUATION.md`, `decisions/ADR-149-graphrag.md`, and `features/RAG-6.11.a/` plan, spec,
  verification); `api/`, `api/eval/scores.json` and `api/eval/baseline.json` are not in it.
