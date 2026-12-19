# ADR-144 — MMR: a top 5 that does not repeat itself, with relevance from the pool rank

- **Date:** 2026-12-19
- **Status:** accepted
- **Deciders:** maintainer (signed plan of RAG-6.7; relevance from the first-stage rank, λ 0.5 after R0)
- **Ticket:** RAG-6.7

## Context
Neighbouring chunks share up to 200 characters and the docs repeat explanations, so the five chunks of a search can say nearly the same thing.
Maximal marginal relevance picks chunks one at a time, weighing relevance against likeness to what is already picked.

## Decision
- **A last stage, like reranking** (`Reranking`, ADR-138): the earlier stages give a pool of `max(k, RETRIEVAL_MMR_CANDIDATES)` (20) and MMR keeps `k`.
  `RerankingFactory` picks the cross-encoder or MMR.
- **Relevance is the place in the pool**, `1 − position / number of chunks in the pool`, not the cosine similarity to the question. Cosine relevance
  would drop the keyword ranking of hybrid and the fusion of a planning step, and a run would then measure two changes (P2). This is not the textbook
  formula.
- **Likeness is the cosine similarity of the stored embeddings.** Nothing is embedded again, no model is asked, no new dependency.
- **λ is `RETRIEVAL_MMR_LAMBDA`, 0.5.** The plan had 0.7; on 5 sample questions (not the golden dataset) it swapped no chunk in or out of a top 5,
  because one rank step is worth only `λ / 20` there. λ 1 keeps the pool order.
- **The first pick is always the first of the pool**, and equal scores keep the pool order. The result is in picking order.
- **Refused together with cross-encoder reranking:** both reorder the pool.
- **Off by default** (`RETRIEVAL_MMR`), recorded in `scores.json` as `mmr`, `mmr_lambda`, `mmr_candidates` only when on.
- **Postgres unreachable when the embeddings are read is a 503**, with no fallback to the pool order.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| Cosine similarity to the question as relevance (textbook, LangChain) | discards the hybrid and fused orders: two changes in one run |
| MMR over the vector store (`max_marginal_relevance_search`) | hides the technique (goal 1) and the search is our own SQL |
| MMR after the cross-encoder | two techniques in one run |
| Pairwise similarity in SQL | the pick is easier to read and test in Python; 20 chunks take a few milliseconds |

## Consequences
- One more query per search (the embeddings of the pool, 2 to 3 ms) and a few milliseconds of arithmetic. No memory cost worth counting (P4).
- With a planning step on, the fusion works on pools of 20 and not of `k`, which changes its result too, as reranking does (ADR-143).
- In `hybrid` mode the nearest chunk need not be first of the pool, so MMR can drop it, and the chat's "not found" check (the smallest distance of the
  returned chunks, ADR-134) can then read differently. In `vector` mode it cannot.
- A dropped near copy may be the chunk that holds a case's excerpt. RAG-6.7.a measures it.

## Revisit when
RAG-6.7.a has its numbers, or chunking changes (6.8, 6.9), which changes how alike neighbouring chunks are.

Measured (RAG-6.7.a, 2026-12-19): dropped. Against hybrid, 3 runs each, recall@5 0.8417 vs 0.8667 and MRR@5 0.6454 vs 0.6492. It stays off
(`docs/features/RAG-6.7.a/verification.md`).
