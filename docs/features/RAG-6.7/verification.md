# RAG-6.7 — verification

## R0 — experiment before any code (2026-12-19)
Code: `main` (`d8c4a05`), `api` image rebuilt from it. Scripts are scratch, run with `docker compose exec -T api python -`.

**The "before" for AC1:** `search(q, 5)` for the 5 RAG-3.6 questions in mode x rerank (fake) x planning (none, multi-query, HyDE, self-query, all fakes).
sha256 of the output: `3915416ca197ba27aa1eb7a9b034d9cd236aa05a84c882f9e0e69d02ed4df0c5`.

**MMR computed outside the app** on the pool of 20 of the same 5 questions (not the golden dataset), ranks of the pool in picking order:

| Mode, question | λ 0.5 | λ 0.7 | λ 0.9 |
|---|---|---|---|
| vector, guard | 1 2 3 5 6 | 1 2 3 4 5 | 1 2 3 4 5 |
| vector, exception filter | 1 3 2 5 4 | 1 3 2 5 4 | 1 2 3 4 5 |
| vector, injection scopes | 1 2 4 3 5 | 1 2 3 4 5 | 1 2 3 4 5 |
| vector, circular dependency | 1 2 3 4 5 | 1 2 3 4 5 | 1 2 3 4 5 |
| vector, rate limit | 1 3 2 4 5 | 1 2 3 4 5 | 1 2 3 4 5 |
| hybrid, guard | 1 4 2 3 6 | 1 2 4 3 5 | 1 2 3 4 5 |
| hybrid, exception filter | 1 4 3 2 5 | 1 2 3 4 5 | 1 2 3 4 5 |
| hybrid, injection scopes | 1 2 3 5 4 | 1 2 3 4 5 | 1 2 3 4 5 |
| hybrid, circular dependency | 1 5 2 6 3 | 1 2 3 5 4 | 1 2 3 4 5 |
| hybrid, rate limit | 1 2 4 3 5 | 1 2 3 4 5 | 1 2 3 4 5 |

- Cosine similarity between chunks of a pool: lowest 0.37 to 0.56, median 0.57 to 0.69, highest 0.82 to 0.99.
- **At λ 0.7 the set of 5 chunks changes for none of the 10 searches**, only the order for 3. At λ 0.5 the set changes for 3 of 10.
- Reading 20 embeddings takes 2 to 3 ms; the read and the pairwise similarities in plain Python about 27 ms.
- In hybrid, the exception-filter question's nearest chunk is at pool rank 8, so it is outside the top 5 with or without MMR.

Gate: **hit** (no top 5 changes its chunks at λ 0.7). Stopped and asked: the maintainer chose λ 0.5 as the default (2026-12-19).
