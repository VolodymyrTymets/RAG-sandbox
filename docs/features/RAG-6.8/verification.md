# RAG-6.8 — verification

## R0 — experiment before any code (2026-12-19)
Code: `main` (`977f21b`), `api` image rebuilt from it. Scripts are scratch, run with `docker compose exec -T api python -`.

- Dev database: 6489 live chunks, 107 MB.
- Cut at 300/50: **23,591 children**, median 227 characters, 886 under 40.
- Embedding 1000 of them with bge-m3 in batches of 32 took 29.9 s: about **11.7 min** for all.
- Throwaway `pgvector:0.8.7-pg16` container, 6489 parents and 23,591 random-vector children: table **133 MB**, the grouped child query
  **85 to 131 ms** (sequential scan, about 127k buffer hits and reads), the coverage query **4 ms**. Container memory 218 MB of the 7.75 GB
  Docker VM. `ollama ps` showed only `bge-m3` (664 MB) loaded.
- **The "before" for AC1:** `search(q, 5)` for 5 sample questions (not the golden dataset) in mode (vector, hybrid) x last stage (none, fake
  rerank, MMR) x planning (none, multi-query, HyDE, self-query, all fakes): 120 lists of chunk ids and distances, sha256
  `0d9da7f495669e77016dd889ed458e89135cf171b58baee715a426952d2679cd`.

Gate (build over 45 min, over 1 GB, or search over 0.5 s): **passed**.

## R1 — the table (2026-12-19)
The rebuilt `api` container migrated the dev database: `alembic_version` is `0005_chunk_children`, and `chunk_children` has `id`, `deleted`,
`parent_id`, `chunk_index`, `content`, `embedding vector(1024)`, `created_at`.

## R2 — the real build (2026-12-19)
`docker compose exec api python -m app.cli --build-child-chunks`:
```
built 22970 child chunks for 6489 chunks     (11 min 42 s)
built 0 child chunks for 0 chunks            (second run, 1.3 s)
```
In the database: 22970 children of 6489 distinct parents; `chunk_children` 131 MB, the database 238 MB (107 MB before).

## R3 — the search (2026-12-19)
**Off (AC1):** with the children in the database, the R0 script's 120 lists are byte-identical to `main` (sha256 `0d9da7f4…`).

**On**, a one-off container with `RETRIEVAL_SMALL_TO_BIG=true`, `vector` mode, against the running `api` (off). `POST /api/v1/search`
`{"question": …, "top_k": 5}` as a seeded client, 200 each; file and distance:

| Question | off (0.05 to 0.07 s) | on (0.09 to 0.25 s) |
|---|---|---|
| What is a guard? | guards 0.354, passport 0.429, guards 0.442, request-lifecycle 0.457, authorization 0.467 | guards 0.354, realtime-chat 0.523, guards 0.442, passport 0.429, multi-tenant-saas 0.497 |
| How do I create an exception filter? | exception-filters 0.288, 0.308, microservices/… 0.316, websockets/… 0.32, exception-filters 0.33 | exception-filters 0.288, passport 0.554, exception-filters 0.383, middlewares 0.474, exception-filters 0.308 |
| What are the injection scopes? | provider-scopes 0.428, 0.442, 0.456, queues 0.484, spring-boot 0.486 | aspnet-core 0.538, provider-scopes 0.428, mikroorm 0.627, module-reference 0.536, mikroorm 0.497 |
| How do I fix a circular dependency? | circular-dependency 0.283, errors 0.308, 0.317, circular-dependency 0.329, types-and-parameters 0.335 | circular-dependency 0.451, types-and-parameters 0.335, errors 0.317, circular-dependency 0.283, swc 0.338 |
| How do I add rate limiting? | rate-limiting 0.318, 0.319, 0.33, authentication 0.33, rate-limiting 0.345 | rate-limiting 0.318, 0.319, deployment 0.429, rate-limiting 0.345, websockets/adapter 0.477 |

**Seen in these samples (not the golden dataset; nothing was tuned):** a short sentence that names the topic in passing can pull its whole chunk
up. For the exception filter question the second result is `passport.md`, whose child "it throws an exception and lets our [exceptions layer]…"
is at 0.315 while the chunk itself is at 0.554. That is the technique as designed; RAG-6.8.a measures what it costs or gains.

**AC7 live:** the children of one chunk deleted → `503 {"error": {"code": "SERVICE_UNAVAILABLE", …}}` and the log line
``chunks without child chunks: run `python -m app.cli --build-child-chunks` ``; the command then built 3 children for 1 chunk and the same
search returned 200.

**Slowest combination** (small-to-big, `hybrid`, self-query; the gate's P4 note): 0.67 to 0.94 s once warm, 4.4 s for the first call, which
loads the chat model.

## R4 — live chat (2026-12-19)
Same one-off container, `POST /api/v1/chat/stream`: "What is the capital city of France?" → `not found in the docs`, `sources` `[]` (0.1 s);
"How do I apply a pipe to a WebSocket gateway?" → answered, sources `realtime-chat.md`, `websockets/gateways.md`, `websockets/pipes.md`, …
No question text in that container's log.

**Eval wiring:** `RETRIEVAL_SMALL_TO_BIG=true uv --directory api run --group eval pytest tests/eval/test_eval_search.py -q`: `1 passed` in
20 min; the run printed `ingestion: done, 6489 chunks stored`, `child chunks: built` (11.5 min) and the header
`retrieval vector · no reranker · small-to-big`. Its scores are not logged or compared here (signed plan); RAG-6.8.a measures.

## After the self-review (2026-12-19)
The review found nothing blocking. Fixed: the coverage rule moved onto `ChildChunkBuilder`, and a chunk soft-deleted while its pieces were being
embedded now gets no children (new database test). Rebuilt `api`: the command built 0 (all covered), and a search with the setting on returned
the same five results as above.

## Checks (2026-12-19)
`ruff check`, `ruff format --check` (380 files), `mypy` (376 files) clean. `TEST_REDIS_URL= uv --directory api run pytest`: 2206 passed.
`api/eval`, `openapi.json`, `uv.lock`, `pyproject.toml` unchanged.

## Not verified
- Whether small-to-big helps: RAG-6.8.a measures it.
- With reranking, MMR, multi-query or HyDE, small-to-big was not run live with it on (the tests cover the stage it changes, not each pair).
- A corpus re-ingest with the children in place was not run; the replaced-file case is covered by a database test.
