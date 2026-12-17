# RAG-6.1 — verification

Evidence per requirement. Tokens and passwords are `<redacted>` (public repo).

## R0 — keyword-query experiment (2026-12-17)

Question: does a keyword query find the chunks that vector search missed in run 0? Read the 8 missed golden cases (q005, q017,
q020, q022, q028, q030, q039, q040). This reads evaluation-set questions, so it tunes on the eval set (plan R0 caveat): the
follow-up eval run is read with that in mind.

How: the real `MarkdownChunker` (size 1000, overlap 200) over the 193 corpus files gave 6489 chunks, the same count as run 0. They
were loaded into a `TEMP` table in the dev Postgres (nothing persisted, no embeddings), and each question ran as
`to_tsvector('english', content) @@ query`, ranked by `ts_rank_cd`. A chunk is right when it has the case's `source_path` and
holds its excerpt (exact text, so a trimming difference could only hide a hit). The scripts are in the session scratchpad, not in the repo.

| Case | AND query (`plainto_tsquery`) matches | OR query matches | Rank of the right chunk, keyword leg alone |
|------|------|------|------|
| q005 | 0 | 2426 | 161 |
| q017 | 0 | 3781 | 119 |
| q020 | 0 | 3935 | 13 |
| q022 | 0 | 2060 | 7 |
| q028 | 0 | 2612 | 2 |
| q030 | 0 | 1457 | 414 |
| q039 | 0 | 1089 | 1 |
| q040 | 0 | 1993 | 3 |

Reading:
- The AND form matches no chunk for any of the 8, so assumption A5 (OR of the lexemes) holds.
- The OR leg alone puts the right chunk in the top 5 for 3 of 8 (q028, q039, q040) and in the top 20 for 5 of 8 (adds q022, q020). The other
  three (q005, q017, q030) rank at 119 to 414: the keyword leg will not rescue them.
- Gate ("noise or nothing for most: stop"): not met. Continue to R1.
- Most queries match thousands of chunks (a natural-language question shares common words with much of the corpus). `ts_rank_cd` has no
  IDF, which is the weakness ADR-134 names; RRF with the vector leg is what keeps this usable.

## R1 — full-text column and index (2026-12-17)

Static and tests (the real commands, `api/`):
- `uv --directory api run ruff check .` → `All checks passed!`; `ruff format --check .` → `301 files already formatted`; `mypy` → `Success: no issues found in 297 source files`.
- `pytest -m "not db and not redis"` → `1328 passed, 372 deselected`.
- `pytest tests/integration/db/test_db_migrations.py test_db_chunk_models.py test_db_document_store_service.py test_db_retrieval_service.py` → `48 passed` (real Postgres in a testcontainer; includes `alembic check` with no difference between the revision and the model, the upgrade over rows stored at 0003, the GIN index definition, and the step down to 0003 that keeps the rows).

Executed on the dev stack (`docker compose up -d --build api ingest`; the boot log shows `Running upgrade 0003_chat -> 0004_chunks_fts`). The
dev volume had no `rag` database (it held an older `poc` one), so an empty `rag` was created by hand; then `--publish-corpus` printed
`published 193 events to document.added` and the `ingest` service stored the corpus:

| Check | Result |
|-------|--------|
| `alembic_version` | `0004_chunks_fts` |
| chunks with `content_tsv IS NULL` | 0 (of 6489 live chunks, 193 documents; the same counts as run 0) |
| `pg_indexes` | `CREATE INDEX chunks_content_tsv_idx ON public.chunks USING gin (content_tsv)` |
| `EXPLAIN` of the OR query (seq scan disabled) | `Bitmap Index Scan on chunks_content_tsv_idx` |
| memory (P4) | index 2656 kB, table 9680 kB, `chunks` with indexes 98 MB (the HNSW index is most of it); no new service or model |

## R2 — keyword leg and RRF in the service (2026-12-17)

Static and tests (real commands, from the repo root with `--directory api`):
- `ruff check .` → `All checks passed!`; `ruff format --check .` → `302 files already formatted`; `mypy` → `Success: no issues found in 298 source files`.
- `pytest -m "not db and not redis"` → `1339 passed, 381 deselected`.
- `pytest tests/unit/test_retrieval_fusion.py tests/integration/db/test_db_retrieval_service.py tests/unit/test_config.py tests/integration/http` → `450 passed`
  (real Postgres: AC3 rare-word chunk reaches the top 3 in `hybrid` and not in `vector`; AC3 a chunk both legs like is first; AC4 a keyword-only hit
  carries its cosine distance (1.0 for an orthogonal embedding), each chunk once, at most `k`, no deleted chunk or document, a stable order on ties;
  AC5 a stop-word question gives the vector order; candidates 2 with `k` 5 still gives 5; AC6 Ollama down and Postgres down are 503 and the question is not logged).
- One test failed on the first run, `test_the_scores_of_the_two_lists_add_up`: my made-up ranking put the compared chunk outside `k`. It was a test arithmetic
  error, not the code; the test was corrected to state the comparison it meant (2/63 for rank 3 in both lists against 1/61 for rank 1 in one).

Executed on the dev stack (`docker compose up -d --build api`, the 6489-chunk corpus of R1), the 5 sample questions of RAG-3.6 through
`RetrievalService.search(q, 5)` inside the `api` container (the host `api/.env` points at another database, so the script ran in the container):

| Q | AC2: `vector` mode, chunk ids before the change = after | `hybrid` top 5, file (cosine distance) |
|---|------|------|
| 1 | identical | passport 0.362, guards 0.407, guards 0.297, i18n 0.415, laravel 0.430 |
| 2 | identical | exception-filters ×5 (0.358 to 0.398) |
| 3 | identical | provider-scopes 0.434, dynamic-modules 0.439, provider-scopes ×3 |
| 4 | identical | circular-dependency 0.280, errors ×3, circular-dependency 0.412 |
| 5 | identical | authentication ×4, workflows (the expected `rate-limiting.md` is still missing, as in RAG-3.6) |

Reading: `hybrid` reorders and changes the top 5; it is a smoke test, not a quality claim (the eval run is the follow-up PR, P2). In Q1 the nearest chunk
by distance (0.297) drops from rank 1 to rank 3: this is the case R3 handles, because the chat's limit reads `chunks[0].distance` today.

## R3 — the chat gate and `/search` under hybrid (2026-12-17)

Failing first (B5): the three new cases of `test_chat_service.py` failed on the unchanged `ChatService.retrieve` (`3 failed, 16 passed`: a near chunk after a far
first one was refused, the nearest-is-last list was refused, and the refusal log named the first chunk's distance). After the change `retrieve` judges
`min(distance)`: `tests/unit/test_chat_service.py tests/unit/test_chat_sources.py` → `31 passed`; the all-beyond-the-limit case passed before and after.
In `vector` mode the list is sorted by distance, so the minimum is the first chunk and run 0 is unchanged (the older cases of that test pass untouched).
Gate commands: `ruff check` clean, `ruff format --check` `302 files already formatted`, `mypy` clean, `pytest -m "not db and not redis"` → `1343 passed`.

Executed: `docker compose run -d --rm --service-ports -e RETRIEVAL_MODE=hybrid --name api-hybrid api` (the compose `api` service reads only `api/.env.development`,
so a shell variable would not reach it; the normal `api` was stopped first and restarted afterwards). Proof of the mode, from inside the container:
`python -c "... get_settings() ..."` printed `mode in container: hybrid 60 20`. Signed in as the seeded client (token never printed or stored), then:

| Call | Result |
|------|--------|
| `POST /search`, sample Q1 (guard) | `passport 0.362, guards 0.407, guards 0.297, i18n 0.415, laravel 0.430`: the same list as R2's `hybrid` script; the i18n and laravel chunks are not in the `vector` top 5, so they come from the keyword leg |
| `POST /search`, sample Q2 (exception filter) | exception-filters ×5, distances 0.358 to 0.397 |
| `POST /search`, off-topic "capital of Australia" | grpc 0.763, booking-system 0.595, i18n 0.626, booking-system 0.634, 0.638: nearest 0.595, every chunk returned, no limit on `/search` |
| `POST /chat/stream`, the same off-topic question | events `token`, `sources`, `done`; `token` text `not found in the docs`, `sources` empty (AC7, P3) |
| `POST /chat/stream`, covered Q1 | answered: `sources` lists passport.md and guards.md first, 148 `token` events |
| container log | `nothing relevant: the nearest chunk is at 0.595, the limit is 0.550`; the question text and chunk text appear 0 times (D8) |
| memory (P4) | `api` container 137.8 MiB; no new service or model |

Not shown: the off-topic refusal would have been the same with the old first-chunk gate here (first chunk 0.763, nearest 0.595, both beyond 0.55); the new
unit cases are what pin the difference.

## Whole integration suite and two corrections (2026-12-17)

`pytest tests/integration` first gave `2 failed, 537 passed`, which the narrower runs above had not shown:
- `test_db_account_models.py::test_the_database_holds_exactly_the_prisma_indexes` lists every index of the schema and so saw `chunks_content_tsv_idx`.
  The expected set gains that index with a `# WHY: RAG-6.1` line. This file was not in the plan's R1 list: a deviation, an index added to a closed set and nothing removed.
- `test_hybrid_puts_a_chunk_both_legs_rank_high_first` was my test's fault: two chunks tied on cosine distance (same direction) and two on keyword rank, so the
  order fell back to a random id and it passed by luck the first time. The chunks now differ in direction and in how often the word occurs.
After the fix: the retrieval test file passed 5 runs in a row (`19 passed` each) and `pytest tests/integration` → `539 passed`.

## Self-review round (`code-reviewer`, 2026-12-17)

1 blocking, 4 should-fix, 3 nits. Fixed:
- **Blocking, soft delete:** `_by_id_statement` (the read of a keyword-only chunk's row) did not filter `Chunk.deleted` / `Document.deleted`, and a chunk soft-deleted between the leg
  statements and that read would have been returned, or raised `KeyError`. It now filters both and `_hybrid_rows` skips ids it can no longer read. New integration test
  `test_the_read_by_id_skips_a_chunk_deleted_after_the_legs_ran`. It was written together with the fix, not shown failing first on the old statement (not verified as failing-first).
- Config: tests pin the `retrieval_mode` default to `vector` and reject a bad mode, `RETRIEVAL_RRF_K=0` and `RETRIEVAL_CANDIDATES` 0 and 201.
- Provider: `tests/unit/test_retrieval_provider.py` shows `get_retrieval_service` passes the mode on (the service has a read-only `mode` property).
- `TEXT_SEARCH_CONFIG` is tied by a test to the column's expression, so a later `simple` configuration cannot change one and miss the other.
- The eval follow-up (ADR-134, EVALUATION.md) now says the two `RetrievalService` constructions in `tests/eval` must receive the mode, or `RETRIEVAL_MODE=hybrid` alone would still measure `vector`.
  The eval code itself is not changed in this PR (P2, out of scope).
- Glossary: the Search and Distance rows no longer contradict ADR-134; one `Literal` now defines the mode (`app.config.RetrievalMode`).
- Accepted, written in ADR-134: the `&`-to-`|` rewrite also changes an `&` inside a quoted lexeme (a URL loses one word from the match).

Re-run after the fixes, each on its own: `ruff check .` → `All checks passed!`; `ruff format --check .` → `303 files already formatted`; `mypy` → `Success: no issues found in 299 source files`;
`pytest` (unit, integration, e2e) → `1735 passed`. On the rebuilt `api` image the 5 sample questions give the same `vector` lists as before the change (AC2) and the same `hybrid` lists as in R2.

## Endpoint run on the final image (2026-12-17, after the review fixes)

Same calls as R3 (`POST /api/v1/search` ×3 and `POST /api/v1/chat/stream` ×2, signed in as the seeded client, token never printed), on the image built from the last commit.
- Default `vector` mode (normal `api` container): Q1 guards.md 0.297 first, then passport 0.362; the off-topic question's nearest chunk is 0.595; the off-topic chat gives `not found in the docs` with empty `sources`; the covered chat is answered (145 `token` events, sources guards.md and passport.md).
- `hybrid` mode (`docker compose run -d --rm --service-ports -e RETRIEVAL_MODE=hybrid --name api-hybrid api`, `mode: hybrid` printed from inside the container): Q1 passport 0.362, guards 0.407, guards 0.297, i18n 0.415, laravel 0.430 (the same list as in R2 and R3); the off-topic chat gives `not found in the docs` with empty `sources`; the covered chat is answered (119 `token` events).
- The one-off container was stopped and the normal `api` restarted: `GET /api/v1/health/live` → `{"status":"ok"}`.
