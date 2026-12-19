# RAG-6.7.a — evaluate MMR: retrieval only, 3 runs, against hybrid

Recorded 2026-12-19. Verdict: **MMR is dropped** (the setting stays, off). It gained on neither score. The numbers are copied from the reports
the runs printed; nothing was written to `api/eval/scores.json`.

## How
Code: `70db945`, in a separate worktree with links to the main checkout's env files and corpus (`git status` there was empty after the runs).
The Docker stack was stopped. The six runs ran one after another, control and technique in turn.

```
RETRIEVAL_MODE=hybrid RETRIEVAL_RERANK=false RETRIEVAL_MULTI_QUERY=false RETRIEVAL_HYDE=false RETRIEVAL_SELF_QUERY=false RETRIEVAL_MMR=false uv --directory api run --group eval pytest tests/eval/test_eval_search.py -p no:cacheprovider
```
The technique is the same command with `RETRIEVAL_MMR=true RETRIEVAL_MMR_LAMBDA=0.5 RETRIEVAL_MMR_CANDIDATES=20`.

Header of every run: `k=5`, `chunk_size=1000 chunk_overlap=200`, `bge-m3 at localhost:11434`, `193 documents, 6489 chunks`,
`corpus digest 74f4474ddc44`, `retrieval hybrid · rrf_k=60 candidates=20 · no reranker`, and
`· MMR lambda=0.5 with 20 candidates` on the technique runs only. 40 cases scored, 6 left out; each run `1 passed`.

## Runs
Time is the wall clock of the whole command, as the script that ran the six commands printed it. Search is the time the 40 searches took, from the progress lines.

| Order | Run | recall@5 | MRR@5 | precision@5 | Not found in the top 5 | Time | Search |
|-------|-----|----------|-------|-------------|------------------------|------|--------|
| 1 | control 1 | 0.8750 | 0.6592 | 0.1750 | q003 q005 q017 q020 q030 | 8m21s | 3.3 s |
| 2 | MMR 1 | 0.8500 | 0.6342 | 0.1700 | q003 q005 q017 q020 q024 q030 | 8m14s | 3.9 s |
| 3 | control 2 | 0.8500 | 0.6292 | 0.1700 | q003 q005 q017 q020 q030 q040 | 8m22s | 3.2 s |
| 4 | MMR 2 | 0.8500 | 0.6379 | 0.1700 | q003 q005 q017 q020 q030 q040 | 8m18s | 3.7 s |
| 5 | control 3 | 0.8750 | 0.6592 | 0.1750 | q003 q005 q017 q020 q030 | 8m17s | 3.2 s |
| 6 | MMR 3 | 0.8250 | 0.6642 | 0.1650 | q003 q005 q006 q017 q020 q030 q040 | 8m17s | 3.6 s |

## Verdict (rule fixed in `spec.md` before the first run)
| | hybrid, mean of 3 | hybrid spread | hybrid + MMR, mean of 3 | gain |
|---|---|---|---|---|
| recall@5 | 0.8667 | 0.0250 | 0.8417 | -0.0250 |
| MRR@5 | 0.6492 | 0.0300 | 0.6454 | -0.0038 |
| precision@5 | 0.1733 | 0.0050 | 0.1683 | -0.0050 |

Neither score gained more than its spread, so MMR is **dropped**. The recall@5 fall equals its spread exactly (one case of 40); it does not
change the verdict, which needs a gain.

## Cases that changed
Moves in or out of the miss lists between control and MMR runs:
- q024 is missed by MMR run 1 only, and q006 by MMR run 3 only; no control misses either.
- q040 is missed by MMR runs 2 and 3 and by control 2: it moves with hybrid alone too.
- No case that all three controls miss is found by an MMR run.

## Checks
On this branch, after the runs: `uv --directory api run pytest` 2165 passed (`tests/unit/test_committed_scores.py` among them),
`ruff check .` `All checks passed!`, `ruff format --check .` 369 files already formatted, `mypy` no issues in 365 source files.

## Not verified
- Which cases changed rank within the top 5: the reports list misses only.
- Why q006 and q024 were lost, and why scores move between runs of the same code.
- Answer scores, the share of refused answers (MMR can change the "not found" check in `hybrid` mode, ADR-144) and latency of a chat request.
- Another λ or pool size, `vector` mode, MMR with self-query: each is its own run (P2).
