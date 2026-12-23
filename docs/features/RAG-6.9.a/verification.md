# RAG-6.9.a — evaluate contextual retrieval: retrieval only, 3 runs, against hybrid

Recorded 2026-12-23. Verdict: **contextual retrieval is dropped** (the setting stays, off). recall@5 fell by more than hybrid's spread; MRR@5 rose,
but by less than its spread. The numbers are copied from the reports the runs printed; nothing was written to `api/eval/scores.json`.

## How
Code: `c27a879` (the 6.9 branch, draft PR #49), in a separate worktree with links to the main checkout's env files and to `api/assets` (corpus
and the git-ignored context cache; `git status` there showed only that link after the runs). The compose stack was stopped during the runs and
`db`, `redis` and `kafka` started again after. The six runs ran one after another, control and technique in turn, each with `-s`.

```
RETRIEVAL_MODE=hybrid RETRIEVAL_RERANK=false RETRIEVAL_MULTI_QUERY=false RETRIEVAL_HYDE=false RETRIEVAL_SELF_QUERY=false RETRIEVAL_MMR=false RETRIEVAL_SMALL_TO_BIG=false RETRIEVAL_CONTEXTUAL=false uv --directory api run --group eval pytest tests/eval/test_eval_search.py -p no:cacheprovider -s
```
The technique is the same command with `RETRIEVAL_CONTEXTUAL=true`.

Header of every run: `k=5`, `chunk_size=1000 chunk_overlap=200`, `stored 193 documents, 6489 chunks`, `corpus digest 74f4474ddc44`,
`retrieval hybrid · rrf_k=60 candidates=20 · no reranker`, and `· contextual (prompt 1)` on the technique runs only, whose logs also say
`built 6489 contextual chunks: 0 contexts written by the model, 6489 from the cache, 0 chunks not located in their file`. 40 cases scored, 6 left
out; each run `1 passed`.

## Runs
Time is the wall clock of the whole command. Search is the time the 40 searches took, from the progress lines.

| Order | Run | recall@5 | MRR@5 | precision@5 | Not found in the top 5 | Time | Search |
|-------|-----|----------|-------|-------------|------------------------|------|--------|
| 1 | control 1 | 0.8750 | 0.6446 | 0.1750 | q003 q005 q017 q020 q030 | 8m12s | 3.3 s |
| 2 | contextual 1 | 0.8250 | 0.6904 | 0.1650 | q004 q005 q009 q030 q031 q036 q039 | 17m22s | 4.3 s |
| 3 | control 2 | 0.8500 | 0.6813 | 0.1700 | q003 q005 q017 q020 q030 q040 | 8m20s | 3.3 s |
| 4 | contextual 2 | 0.8250 | 0.6954 | 0.1650 | q004 q005 q009 q030 q031 q036 q039 | 17m42s | 4.5 s |
| 5 | control 3 | 0.9000 | 0.6604 | 0.1800 | q005 q017 q020 q030 | 8m28s | 3.4 s |
| 6 | contextual 3 | 0.8000 | 0.6717 | 0.1600 | q004 q005 q009 q030 q031 q036 q039 q040 | 17m51s | 4.4 s |

Building `chunk_contexts` from the cache took 9m10s to 9m20s of each contextual run.

## Verdict (rule fixed in `spec.md` before the first run)
| | hybrid, mean of 3 | hybrid spread | hybrid + contextual, mean of 3 | gain |
|---|---|---|---|---|
| recall@5 | 0.8750 | 0.0500 | 0.8167 | -0.0583 |
| MRR@5 | 0.6621 | 0.0367 | 0.6858 | +0.0237 |
| precision@5 | 0.1750 | 0.0100 | 0.1633 | -0.0117 |

recall@5 fell by more than its spread and MRR@5 gained less than its spread, so contextual retrieval is **dropped**. Not "mixed": that needs a
rise larger than the spread.

## Cases that changed
- **Lost, in all three contextual runs and in no control run:** q004, q009, q031, q036, q039 (five cases). q040 was lost in one contextual run
  and one control run.
- **Gained, in all three contextual runs and in no control run:** q017, q020 (two cases, missed in all three controls). q003 was found in all
  three contextual runs and in one control run.
- Net: -3 sources found, in the direction of the recall mean. The lost cases are five how-to questions; no cause was looked into.
- The control's own spread is large (recall@5 0.8500 to 0.9000, MRR@5 0.6446 to 0.6813 within one day), as RAG-6.5.a to 6.8.a found; the
  contextual runs vary less (recall@5 0.8000 to 0.8250), and their five lost cases are the same in every run.

## Not verified
- Rank changes within the top 5, which the reports do not print.
- Answer scores, the refused-case count and latency of a chat request.
- Whether another context prompt, a window, or contexts in one ranking only would do better (each its own run, P2); `vector` mode.
- The contexts were written by `qwen3:8b` shown the whole file, which holds each golden excerpt; the eval cannot tell if that helped. No question
  text reached the model.
- The numbers hold for `c27a879`; PR #49 may change after review.
