# RAG-6.5.a — evaluate HyDE: retrieval only, 3 runs, against hybrid

Recorded 2026-12-19. Verdict: **HyDE is dropped** (the setting stays, off). The numbers are copied from the reports the runs printed; nothing was written to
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
| control 3 | `f76ebc1` | 0.8750 | 0.6854 | 0.1750 | q003 q005 q017 q020 q030 |

Controls 1 and 2 ran in the main checkout on `489f46f`; `git status` before and after showed no change under `api/`, only this folder,
`dump.rdb` and `.serena/` untracked.

The three controls are the same code and settings and differ, so hybrid's search scores are not repeatable between runs. The cause was
not looked into. The scope breakdown's "same scores every time, so one run decides" does not hold for hybrid.

## Hybrid + HyDE
The control command with `RETRIEVAL_HYDE=true`. Code: `f76ebc1`, whose `api/` equals `489f46f`'s. Control 3 and these runs ran from a
separate worktree at that commit, with links to the main checkout's env files and corpus. Each header was the controls' plus `· HyDE`;
40 cases scored, 6 left out; each `1 passed`.

| Run | recall@5 | MRR@5 | precision@5 | Not found in the top 5 | Time |
|-----|----------|-------|-------------|------------------------|------|
| HyDE 1 | 0.8000 | 0.5988 | 0.1600 | q003 q005 q017 q020 q024 q030 q031 q034 | 12m15s |
| HyDE 2 | 0.8250 | 0.6008 | 0.1650 | q003 q005 q006 q017 q020 q030 q034 | 12m10s |
| HyDE 3 | 0.8750 | 0.6613 | 0.1750 | q003 q005 q017 q030 q034 | 12m02s |

A hybrid run took about 8m16s, so the passage added about 4 minutes for 40 searches.

## Verdict (rule fixed in `spec.md` before the first HyDE run)
| | hybrid, mean of 3 | hybrid spread | hybrid + HyDE, mean of 3 | gain |
|---|---|---|---|---|
| recall@5 | 0.8667 | 0.0250 | 0.8333 | -0.0333 |
| MRR@5 | 0.6562 | 0.0521 | 0.6203 | -0.0359 |
| precision@5 | 0.1733 | 0.0050 | 0.1667 | -0.0067 |

Neither gain is above its spread (both are below zero), so HyDE is **dropped**. The fall in recall@5 is larger than hybrid's spread
(about 1.3 cases); the fall in MRR@5 is inside it, so it is not shown to rank worse.

Cases: q034 is missed by all three HyDE runs and by no control. q024 and q031 (run 1) and q006 (run 2) are missed by one HyDE run and
no control. q020 is missed by every control and found by HyDE run 3 only. q040, missed by control 1, is found by all three HyDE runs.
No cause was looked into.

## Not verified
- Answer scores, the share of refused answers and latency of a chat request: not run.
- Why scores move between runs. HyDE's runs moved more than hybrid's; the passage and the index are not separated here.
- Other HyDE settings (replace instead of fuse, another prompt or length, with reranking): each is its own run (P2).
