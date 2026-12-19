# RAG-6.7 — MMR: a top 5 that does not repeat itself

## Problem
Neighbouring chunks share up to 200 characters (`CHUNK_OVERLAP`), and the docs repeat the same explanation on several pages. The five chunks of a
search can therefore say nearly the same thing, and a different, useful chunk at rank 6 to 20 never reaches the model.

## Goal / business value
Goal 1 (learn a technique: maximal marginal relevance) and goal 2 (it is measured against the previous best, in RAG-6.7.a).

## Scope
- in: `RETRIEVAL_MMR`, off by default. The first stage and query planning return a pool of `max(k, RETRIEVAL_MMR_CANDIDATES)` chunks, and MMR picks
  `k` of them one at a time: the highest `λ · relevance − (1 − λ) · (highest cosine similarity to a chunk already picked)`.
  `relevance` is `1 − position / number of chunks in the pool` (position from 0), so it follows whatever ranking produced the pool. `λ` is `RETRIEVAL_MMR_LAMBDA`.
  It applies to `/search` and the chat. An eval run records it.
- **out (explicit):** the eval run and its row in the results log (6.7.a); tuning `λ` on the golden dataset; cosine-to-question relevance (textbook
  MMR); combining with cross-encoder reranking; migrations, re-ingestion, changes to chunking; client or `openapi.json` changes; a new dependency;
  making it the default.

Relevance from the first-stage rank was decided by the maintainer on 2026-12-19: cosine relevance would drop the keyword ranking of hybrid, and the
6.7.a run would then measure two changes (P2).

## Acceptance criteria
- [ ] AC1 Given the setting off, when searching in `vector` or `hybrid`, with or without a planning step or reranking, then the chunk ids equal those of `main`.
- [ ] AC2 Given it on with `λ = 1`, then the result is the first `k` chunks of the pool in pool order.
- [ ] AC3 Given it on and a pool whose top chunks are near copies, then a different chunk further down is picked before the second copy.
- [ ] AC4 Given it on, then the first chunk returned is the first chunk of the pool.
- [ ] AC5 Given a returned chunk, its distance is its cosine distance to the question, unchanged.
- [ ] AC6 Given equal scores, then the chunk earlier in the pool wins, so a search returns the same order every time.
- [ ] AC7 Given Postgres is unreachable when the embeddings are read, then 503, with no fallback to the pool order; no log holds the question.
- [ ] AC8 Given it on together with `RETRIEVAL_RERANK`, then the app refuses to start and names both.
- [ ] AC9 `scores.json` and `baseline.json` keep their bytes; an eval run with the setting on records `mmr`, `mmr_lambda` and `mmr_candidates`.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| Pool of 0 or 1 chunk | returned as it is, no embeddings read | assumption |
| Fewer chunks than `k` | all of them, in MMR order | assumption |
| `λ = 0` | the first pick is still pool rank 1 (all tie), then pure diversity | follows from the formula |
| With multi-query, HyDE or self-query | works on the fused pool; that pool is 20 and not `k`, which changes the fusion too, as with reranking (ADR-143) | assumption |
| `hybrid` mode, "not found" check | the check reads the smallest distance of the returned list (ADR-134); MMR can drop the nearest chunk if it is not rank 1, so a refusal can change. In `vector` mode rank 1 is the nearest, so it cannot | assumption |
| A chunk soft-deleted between the search and the read | its embedding is still read: the pool is already fixed | assumption |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Default `λ` | 0.5. The plan said 0.7; R0 showed it swaps no chunk in or out of a top 5 on the sample questions (maintainer, 2026-12-19) | decided |
| 2 | Run it together with the cross-encoder? | No: both reorder the pool; one change per run (P2) | no |
| 3 | Default pool | 20, as reranking | no |
