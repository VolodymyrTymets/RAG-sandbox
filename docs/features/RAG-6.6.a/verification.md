# RAG-6.6.a — evaluate self-query: retrieval only, 3 runs, against hybrid

Recorded 2026-12-19. Verdict: **self-query is kept** (the setting stays, off by default), by a small margin on MRR@5 alone. The numbers are
copied from the reports the runs printed; nothing was written to `api/eval/scores.json`.

## How
Code: `3fe0b9c`, in a separate worktree with links to the main checkout's env files and corpus (`git status` there was empty after the runs).
The Docker stack was stopped. The six runs ran one after another, control and technique in turn.

```
RETRIEVAL_MODE=hybrid RETRIEVAL_RERANK=false RETRIEVAL_MULTI_QUERY=false RETRIEVAL_HYDE=false RETRIEVAL_SELF_QUERY=false uv --directory api run --group eval pytest tests/eval/test_eval_search.py -p no:cacheprovider
```
The technique is the same command with `RETRIEVAL_SELF_QUERY=true`.

Header of every run: `k=5`, `chunk_size=1000 chunk_overlap=200`, `bge-m3 at localhost:11434`, `193 documents, 6489 chunks`,
`corpus digest 74f4474ddc44`, `retrieval hybrid · rrf_k=60 candidates=20 · no reranker`, and `· self-query` on the technique runs only.
40 cases scored, 6 left out; each run `1 passed`.

## Runs
Time is the wall clock of the whole command, `uv` start included.

| Order | Run | recall@5 | MRR@5 | precision@5 | Not found in the top 5 | Time |
|-------|-----|----------|-------|-------------|------------------------|------|
| 1 | control 1 | 0.8750 | 0.6708 | 0.1750 | q003 q005 q017 q020 q030 | 8m04s |
| 2 | self-query 1 | 0.8500 | 0.6842 | 0.1700 | q003 q005 q006 q017 q020 q030 | 8m36s |
| 3 | control 2 | 0.8750 | 0.6550 | 0.1750 | q003 q005 q017 q020 q030 | 8m04s |
| 4 | self-query 2 | 0.8500 | 0.6717 | 0.1700 | q003 q005 q006 q017 q030 q034 | 8m36s |
| 5 | control 3 | 0.8500 | 0.6479 | 0.1700 | q003 q005 q017 q020 q030 q040 | 8m03s |
| 6 | self-query 3 | 0.8750 | 0.7079 | 0.1750 | q003 q005 q017 q020 q030 | 8m33s |

The search part took 3.2 to 3.4 s for the control and 38 to 39 s with self-query: about 0.9 s more for each of the 40 searches.

## Verdict (rule fixed in `spec.md` before the first run)
| | hybrid, mean of 3 | hybrid spread | hybrid + self-query, mean of 3 | gain |
|---|---|---|---|---|
| recall@5 | 0.8667 | 0.0250 | 0.8583 | -0.0083 |
| MRR@5 | 0.6579 | 0.0229 | 0.6879 | +0.0300 |
| precision@5 | 0.1733 | 0.0050 | 0.1717 | -0.0017 |

The MRR@5 gain is above its spread, and neither score fell by more than its spread, so self-query is **kept**.

## How strong this is
- The margin is 0.0071 above the spread. The lowest self-query MRR@5 (0.6717) is 0.0009 above the highest control of this session.
- In RAG-6.5.a, on the code before RAG-6.6, hybrid read MRR@5 from 0.6333 to 0.6946. The self-query mean (0.6879) is inside that range.
  Those runs are not controls here.
- Over 40 cases the gain is 1.2 in summed reciprocal rank, and its margin over the spread is about 0.28: less than one case moving from
  rank 2 to rank 1 (0.5).
- recall@5 did not rise. q006 is missed by self-query runs 1 and 2 and by no control of this session (HyDE run 2 of RAG-6.5.a missed it
  too); q034 by self-query run 2 only. q020 is found by self-query run 2 and by no control; q040 is missed by control 3 only.
- The reports list misses only, so which cases ranked higher, and so made the MRR@5 gain, is not known.

## Not verified
- Answer scores, the share of refused answers and latency of a chat request: not run.
- Which section the model picked for any golden case, and why a case changed: not looked into.
- Why scores move between runs of the same code.
- Self-query with reranking, or any other variant: each is its own run (P2).
