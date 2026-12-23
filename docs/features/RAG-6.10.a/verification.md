# RAG-6.10.a — verification

Corrective RAG, measured. Code under test: commit `b47bdbb` (the full runs recorded `b47bdbb` in `scores.json`). 2026-12-23, one machine, Ollama on the host (`bge-m3`, `qwen3:8b`), the compose stack stopped while the runs went. The runs ran in a git worktree at that commit with the same `.env` files and corpus.

**Verdict by the rule fixed in `spec.md`: dropped.** The setting stays, off.

## Commands
Both sides use hybrid search and no other technique: the overrides below set every other technique false whatever `api/.env` says. The only difference is `CHAT_CORRECTIVE`. `OV` stands for:
`RETRIEVAL_MODE=hybrid RETRIEVAL_RERANK=false RETRIEVAL_MULTI_QUERY=false RETRIEVAL_HYDE=false RETRIEVAL_SELF_QUERY=false RETRIEVAL_MMR=false RETRIEVAL_SMALL_TO_BIG=false RETRIEVAL_CONTEXTUAL=false CHAT_QUERY_REWRITE=false`

```
OV CHAT_CORRECTIVE=<false|true> uv --directory api run --group eval pytest tests/eval/test_eval_graph_search.py -p no:cacheprovider -s     # 3 runs a side
OV CHAT_CORRECTIVE=false EVAL_NEW_BASELINE=hybrid-graph-path uv --directory api run --group eval pytest tests/eval -p no:cacheprovider -s
OV CHAT_CORRECTIVE=true  EVAL_NEW_BASELINE=corrective-RAG    uv --directory api run --group eval pytest tests/eval -p no:cacheprovider -s
```
All 8 runs ended `passed` (the search-only ones `1 passed`, the full ones `9 passed`). Headers: `retrieval hybrid · rrf_k=60 candidates=20 · no reranker` on the control runs and the same line plus `corrective (max 2 retries)` on the technique runs. The search is `GraphSearcher`: the first chunks event of the turn graph, so the chunks the loop ends with, with the chat's `RETRIEVAL_MAX_DISTANCE` (0.55) applied. These scores are comparable with each other, not with the earlier hybrid rows of `EVALUATION.md`, which are raw retrieval.

## Retrieval only, 3 runs a side (40 answerable cases)
| Run | recall@5 | MRR@5 | precision@5 | not-answerable with no chunk | time |
|-----|----------|-------|-------------|-------------------------------|------|
| control 1 | 0.8750 (35/40) | 0.6667 | 0.1750 | 1 of 6 | 8m16s |
| control 2 | 0.8500 (34/40) | 0.6458 | 0.1700 | 1 of 6 | 8m19s |
| control 3 | 0.8750 (35/40) | 0.6708 | 0.1750 | 1 of 6 | 8m17s |
| **control mean** | **0.8667** | **0.6611** | **0.1733** | 1 of 6 | |
| corrective 1 | 0.8750 (35/40) | 0.6729 | 0.1750 | 3 of 6 | 12m50s |
| corrective 2 | 0.8500 (34/40) | 0.6521 | 0.1700 | 3 of 6 | 12m53s |
| corrective 3 | 0.8750 (35/40) | 0.6621 | 0.1750 | 3 of 6 | 12m49s |
| **corrective mean** | **0.8667** | **0.6624** | **0.1733** | 3 of 6 | |

Control spread (high minus low): recall@5 0.0250, MRR@5 0.0250.

| Score | Gain (technique mean minus control mean) | Control spread | Beyond the spread? |
|-------|-----------------------------------------|----------------|--------------------|
| recall@5 | 0.0000 | 0.0250 | no |
| MRR@5 | +0.0013 | 0.0250 | no |
| precision@5 | 0.0000 | not decisive | |

Neither score fell by more than its spread, but neither rose by more than it either. **"Kept" needs at least one gain larger than its spread, so the rule gives dropped** (the "mixed" case needs a gain or a loss beyond a spread, and there is none).

**Misses**, by run (the control three: q003 q005 q017 q020 q030, plus q040 in run 2; the technique three: q005 q017 q020 q030 q040 in run 1, q003 q005 q017 q020 q030 q040 in run 2, q003 q005 q017 q020 q030 in run 3). q005, q017, q020 and q030 were missed in all six runs. q040 moved in and out on both sides; q003 was missed by every control and by corrective runs 2 and 3, and found by corrective run 1 only (one run of three). Nothing here is a change beyond the run-to-run movement.

**Not-answerable questions (P3).** With the loop off 1 of 6 ended with no chunk, which would have been a "not found" answer; with it on 3 of 6, in all three runs of each side. That is the technique doing its job (two more unanswerable questions end in "not found"), but it is a count of six cases, not part of the verdict rule, and it says nothing about what the chat then answers.

**Cost.** About 4.5 minutes more per search-only run (8m17s to 12m50s), almost all of it grader and reformulator calls, one to three searches per question.

## One full run a side (answer scores)
| Score | control (loop off) | corrective | change |
|-------|--------------------|------------|--------|
| recall@5 | 0.8500 (34/40) | 0.8500 (34/40) | 0 |
| MRR@5 | 0.6292 | 0.6729 | +0.0437 |
| precision@5 | 0.1700 | 0.1700 | 0 |
| faithfulness | 0.9541 | 0.9377 | -0.0164 |
| answer relevancy | 0.9719 | 0.9663 | -0.0056 |
| context precision | 0.8858 | 0.8935 | +0.0077 |
| mean score | 0.7435 | 0.7484 | +0.0049 |
| judged / refused | 36 / 4 | 36 / 4 | same |
| time | 56m29s | 1h00m10s | +3m41s |

Refused answerable cases on both sides: q003, q005, q017, q040. No answer score fell by more than 0.05 and refused answerable cases did not rise, so the answer limits hold. They do not rescue the verdict: the first condition (a retrieval gain beyond the spread) fails. The full-run MRR@5 gap of +0.0437 is the control run's low reading (0.6292, the lowest of its four) against a technique run in the middle of its range (0.6729): it is not a result, and the three search-only runs say the loop does not move MRR@5. These two entries are in `api/eval/scores.json` as series starts (`hybrid-graph-path`, `corrective-RAG`); both are one run, and the answers are sampled, so a gap of 0.02 on an answer score is noise (`docs/EVALUATION.md`).

## Other checks
- `uv --directory api run pytest tests/unit/test_committed_scores.py tests/unit/test_baseline_frozen.py`: 12 passed on the PR branch with the two new entries. Run 0 and the frozen defaults hold.
- `uv --directory api run pytest tests/eval --collect-only -q` lists no graph-search test; naming `tests/eval/test_eval_graph_search.py` collects 1.
- The real-model check of `GraphSearcher` (loop off 0.1 s a question warm; loop on 5.5 to 10.3 s for an answerable one, 20.3 s for a question searched three times) is how the cost above was first seen.

## Not verified
- The answers the chat gives to the not-answerable questions with the loop on (only whether a chunk is left was counted); share of not-answerable questions refused is its own planned metric (`EVALUATION.md`).
- Any technique other than hybrid underneath; the retries limit other than 2; the prompts of the grader and the reformulator were not varied.
- One full run a side: answer-score differences of this size are inside the noise of the answers, and the judge is the model that wrote them.
- Why the loop does not help: not looked into. The four cases missed in every run were not traced through the grader and the reformulator.
- Latency in the chat (Langfuse) was not measured; the times above are the eval's.
