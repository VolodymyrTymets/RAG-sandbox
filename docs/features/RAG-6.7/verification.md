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

## R1 — the real classes (2026-12-19)
`MmrReranking` with `ChunkEmbeddingsReader` in the rebuilt `api` container, on the same pools: the picks equal the R0 table in all 30 cases, about 5 ms
per search (`math.sumprod` over unit vectors).

## R2 — the default path (2026-12-19)
With MMR off the R0 script's 80 lists are byte-identical to the "before" (sha256 `3915416c…`, AC1).

## R3 — live (2026-12-19)
A one-off container with `RETRIEVAL_MMR=true`, `RETRIEVAL_RERANK=false`, `CHAT_QUERY_REWRITE=false`, `vector` mode, λ 0.5, against the running `api`
(off). Signed in as a seeded client. `POST /api/v1/search` `{"question": …, "top_k": 5}`, 200 each:

| Question | off (0.29 s, 0.06 s) | on (0.30 s, 0.07 s) |
|---|---|---|
| what is a guard | guards.md 0.297, passport 0.362, guards.md 0.385, 0.398, 0.407 | guards.md 0.297, passport 0.362, guards.md 0.385, 0.407, faq/request-lifecycle.md 0.407 |
| circular dependency | 0.28, 0.336, 0.361, 0.37, 0.387 | the same five |

`POST /api/v1/chat/stream`, MMR on: "What is the capital city of France?" → `not found in the docs`, `sources` `[]`; "How do I apply a pipe to a
WebSocket gateway?" → answered with `@UsePipes()`, sources from `websockets/pipes.md`, `tutorials/realtime-chat.md`, `websockets/adapter.md`.

AC8: boot with `RETRIEVAL_MMR` and `RETRIEVAL_RERANK` both true fails with `retrieval_mmr and retrieval_rerank cannot both be on: switch one off`.
No sample question text in the MMR container's logs (searched).

## Checks
`ruff check`, `ruff format --check` (369 files), `mypy` (365 files) clean. `TEST_REDIS_URL= uv run pytest`: `tests/unit` 1508 passed,
`tests/integration tests/e2e` 655 passed. `api/eval`, `openapi.json`, `uv.lock`, `pyproject.toml` unchanged.

## Not verified
- No eval run: whether MMR helps is RAG-6.7.a's measurement. The eval fixtures were not run.
- AC7 (database down at the embedding read) is shown by the db test of the reader, not on the live stack.
- MMR with multi-query, HyDE, self-query or `hybrid` was not run live with MMR on.

## Self-review fixes
`code-reviewer`: 0 blocking. Added the missing test of the `RETRIEVAL_MMR` to service mapping, reworded the eval header line ("candidates", not
"pool") and added the glossary entry for the MMR candidate pool. After that: `mypy`, `ruff check`, `ruff format --check` (369 files) clean;
`uv --directory api run pytest`: 2165 passed. The live `/search` and `/chat/stream` calls with MMR on were repeated, same results.
