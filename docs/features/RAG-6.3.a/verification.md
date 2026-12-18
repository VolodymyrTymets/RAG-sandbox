# RAG-6.3.a — evaluate multi-query: retrieval only, 1 run, against the previous best

Recorded 2026-12-18. The numbers are copied from the report the run printed; the log itself is not kept in the repo, and nothing was written to `api/eval/scores.json`.

## Run
```
RETRIEVAL_MODE=hybrid RETRIEVAL_MULTI_QUERY=true uv --directory api run --group eval pytest tests/eval/test_eval_search.py -q -p no:cacheprovider
```
- Code: commit `8ba7faf` of `feat/RAG-6.3-multi-query` (clean tree), PR #35. Reranking off (the maintainer decision of 2026-12-18 keeps it off), so the run differs from the previous best, hybrid, by multi-query only (P2).
- Only the search module ran: it prints the report and, as the runbook says, a run of one module writes nothing to `scores.json`. The answer scores were not run.
- Header printed by the run: `k=5 · chunk_size=1000 chunk_overlap=200`, `embedding model bge-m3 at localhost:11434`, `stored 193 documents, 6489 chunks · corpus digest 74f4474ddc44`, `retrieval hybrid · rrf_k=60 candidates=20 · no reranker · multi-query of 3 variants`.
- Result: `1 passed in 654.79s (0:10:54)`; 40 answerable cases scored, 6 not answerable left out.

## Scores
| | previous best: hybrid (`scores.json`, commit `e2f5f5a`) | hybrid + multi-query | run 0 (vector) |
|---|---|---|---|
| recall@5 | 0.8750 | 0.7750 (31/40) | 0.8000 |
| MRR@5 | 0.6854 | 0.5279 | 0.6875 |
| precision@5 | 0.1750 | 0.1550 | 0.1600 |

Not found in the top 5 (9): q003, q005, q009, q017, q020, q022, q028, q030, q031. Run 0 missed q005, q017, q020, q022, q028, q030, q039, q040; so q003, q009 and q031 are new misses and q039 and q040 are found. Hybrid's own miss list was not printed to the repo, so it is not compared here.

## Verdict
The technique does not beat the previous best on any search score, and is below run 0 too; run 0's spread on these scores is zero. Marked **dropped** in `docs/EVALUATION.md`: the setting stays, off. No cause was looked into.

## Not verified
- Answer scores (faithfulness, relevancy, context precision) and the share of refused answers: not run. The risk noted in ADR-137 (the question's nearest chunk dropping out of the fused top 5, so the chat refuses) is unmeasured.
- One run only. The expander runs at temperature 0, but nothing here shows that Ollama returns identical wordings on a second run.
- Multi-query with other settings (a different variant count, weighting the original question higher, a pool other than 20) was not tried: one change per run (P2).
