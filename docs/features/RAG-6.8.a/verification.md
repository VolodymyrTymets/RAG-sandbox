# RAG-6.8.a — evaluate small-to-big: retrieval only, 3 runs, against hybrid

Recorded 2026-12-20. Verdict: **small-to-big is dropped** (the setting stays, off). recall@5 fell by three times hybrid's spread and MRR@5 did
not move. The numbers are copied from the reports the runs printed; nothing was written to `api/eval/scores.json`.

## How
Code: `89af4f7` (the 6.8 branch, draft PR #47), in a separate worktree with links to the main checkout's env files and corpus (`git status`
there was empty after the runs). The compose stack was stopped. The six runs ran one after another, control and technique in turn.

```
RETRIEVAL_MODE=hybrid RETRIEVAL_RERANK=false RETRIEVAL_MULTI_QUERY=false RETRIEVAL_HYDE=false RETRIEVAL_SELF_QUERY=false RETRIEVAL_MMR=false RETRIEVAL_SMALL_TO_BIG=false uv --directory api run --group eval pytest tests/eval/test_eval_search.py -p no:cacheprovider
```
The technique is the same command with `RETRIEVAL_SMALL_TO_BIG=true CHILD_CHUNK_SIZE=300 CHILD_CHUNK_OVERLAP=50`.

Header of every run: `k=5`, `chunk_size=1000 chunk_overlap=200`, `bge-m3 at localhost:11434`, `193 documents, 6489 chunks`,
`corpus digest 74f4474ddc44`, `retrieval hybrid · rrf_k=60 candidates=20 · no reranker`, and `· small-to-big` on the technique runs only, whose
logs also say `child chunks: built`. 40 cases scored, 6 left out; each run `1 passed`.

## Runs
Time is the wall clock of the whole command. Search is the time the 40 searches took, from the progress lines.

| Order | Run | recall@5 | MRR@5 | precision@5 | Not found in the top 5 | Time | Search |
|-------|-----|----------|-------|-------------|------------------------|------|--------|
| 1 | control 1 | 0.8500 | 0.6375 | 0.1700 | q003 q005 q017 q020 q030 q040 | 8m23s | 3.4 s |
| 2 | small-to-big 1 | 0.7750 | 0.6238 | 0.1550 | q003 q004 q005 q006 q009 q011 q016 q017 q020 | 19m43s | 6.7 s |
| 3 | control 2 | 0.8500 | 0.6142 | 0.1700 | q003 q005 q017 q020 q030 q040 | 8m25s | 3.5 s |
| 4 | small-to-big 2 | 0.8000 | 0.6454 | 0.1600 | q004 q005 q006 q009 q011 q016 q017 q020 | 19m53s | 6.8 s |
| 5 | control 3 | 0.8750 | 0.6479 | 0.1750 | q005 q017 q020 q030 q040 | 8m22s | 3.3 s |
| 6 | small-to-big 3 | 0.7750 | 0.6446 | 0.1550 | q003 q004 q005 q006 q009 q011 q016 q017 q020 | 19m57s | 6.8 s |

Building the child chunks took about 11.5 minutes of each technique run.

## Verdict (rule fixed in `spec.md` before the first run)
| | hybrid, mean of 3 | hybrid spread | hybrid + small-to-big, mean of 3 | gain |
|---|---|---|---|---|
| recall@5 | 0.8583 | 0.0250 | 0.7833 | -0.0750 |
| MRR@5 | 0.6332 | 0.0337 | 0.6379 | +0.0047 |
| precision@5 | 0.1717 | 0.0050 | 0.1567 | -0.0150 |

recall@5 fell by more than its spread and MRR@5 gained less than its spread, so small-to-big is **dropped**.

## Cases that changed
Moves in or out of the miss lists between control and small-to-big runs:
- **Lost:** q004, q006, q009, q011 and q016 are missed by all three small-to-big runs and by no control.
- **Gained:** q030 and q040 are missed by all three controls and found by all three small-to-big runs.
- q003 moves on both sides (missed by controls 1 and 2 and small-to-big runs 1 and 3).

A net loss of three cases with the mean MRR@5 about unchanged, so the cases still found must rank higher on average. Which ones moved was not
looked at.

## Checks
On this branch, after the runs: `ruff check .` `All checks passed!`, `ruff format --check .` 380 files already formatted, `mypy` no issues in 376
source files, `pytest` 2206 passed, run in parts (unit 1759, integration 428, e2e 16, and 3 database tests under `tests/unit`). The first try hung in
the image test: the Docker credential helper did not answer, so the tests ran with an empty `DOCKER_CONFIG`.

## Not verified
- Why the five cases were lost and the two gained: only miss lists are printed, and no case was looked into.
- Which cases changed rank within the top 5.
- Answer scores, the share of refused answers (small-to-big can change the "not found" behaviour, ADR-145) and latency of a chat request. The
  search time above is from the eval only.
- Another child size or overlap, `vector` mode, small-to-big with self-query or reranking: each is its own run (P2).
