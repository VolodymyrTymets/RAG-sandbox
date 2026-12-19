# RAG-6.5.a — evaluate HyDE (in progress)

Recorded 2026-12-19. **No HyDE run has been made yet.** The numbers are copied from the reports the runs printed; nothing was written to
`api/eval/scores.json`.

## Hybrid, no reranker: the control
```
RETRIEVAL_MODE=hybrid RETRIEVAL_RERANK=false RETRIEVAL_MULTI_QUERY=false RETRIEVAL_HYDE=false uv --directory api run --group eval pytest tests/eval/test_eval_search.py -p no:cacheprovider
```
Header of each run made today: `k=5`, `chunk_size=1000 chunk_overlap=200`, `bge-m3 at localhost:11434`, `193 documents, 6489 chunks`,
`corpus digest 74f4474ddc44`, `retrieval hybrid · rrf_k=60 candidates=20 · no reranker`, 40 cases scored, 6 left out.

| Run | Code | recall@5 | MRR@5 | precision@5 | Not found in the top 5 |
|-----|------|----------|-------|-------------|------------------------|
| recorded 2026-12-17 (`scores.json`) | `e2f5f5a` | 0.8750 | 0.6854 | 0.1750 | not listed |
| old code, today (`RETRIEVAL_MULTI_QUERY` and `_HYDE` do not exist there) | `e2f5f5a` | 0.8750 | 0.6946 | 0.1750 | q003 q005 q017 q020 q030 |
| control 1 | `489f46f` | 0.8500 | 0.6333 | 0.1700 | q003 q005 q017 q020 q030 q040 |
| control 2 | `489f46f` | 0.8750 | 0.6500 | 0.1750 | q003 q005 q017 q020 q030 |

Controls 1 and 2 ran in the main checkout on `489f46f`; `git status` before and after showed no change under `api/`, only this folder,
`dump.rdb` and `.serena/` untracked.

Controls 1 and 2 are the same code and settings and differ, so hybrid's search scores are not repeatable between runs. The cause was not
looked into. The scope breakdown's "same scores every time, so one run decides" does not hold for hybrid.

## Not verified
- HyDE's scores, and the HyDE eval fixture: not run yet.
- The cause of the movement between runs.
