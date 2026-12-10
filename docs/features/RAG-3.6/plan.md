# RAG-3.6 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr · 2026-12-10 

Pattern followed: `api/app/routers/chat.py` + `get_chat_service` in `api/app/dependencies.py` (a signed-in POST over the
retrieval service, which opens its own session, ADR-117). The router is shaped like `api/app/routers/account.py`
(`response_model`, schema out). No new pattern, so no ADR. Branch: `feat/RAG-3.6-vector-search`.

## Contract changes
- boundary: new `POST /api/v1/search`, Bearer access token, body `{"question": str, "top_k"?: int}` (question as the chat's:
  trimmed, 1 to 2000 characters; `top_k` 1 to 20, default `RETRIEVAL_TOP_K`). 200:
  `{"results": [{"chunk_id", "source_path", "headings": [str], "content", "distance": float}]}`, nearest first.
  `distance` is the cosine distance (0 = same direction). Errors in the standard body: 401, 422, 503. Additive; no consumer.
  POST keeps the question out of URLs and access logs (rule D8, as ADR-117).
- internal: `RetrievedChunk` gains `distance: float`.
- data: none, no migration. config: none new.
- generated output: `api/openapi.json` via `uv --directory api run python -m app.cli --export-openapi`.

## Requirements (ordered, each independently verifiable)

### R1 — Retrieval returns the distance (S)
- before any code change: the spec's 5 questions through `RetrievalService.search(q, settings.retrieval_top_k)` (what the
  chat passes to the model) in the `api` container; the ordered `chunk_id` lists are saved in the scratchpad (AC9).
- files: `api/app/services/chat/retrieval.py` (change: also select the cosine distance with a label and put it in `RetrievedChunk`;
  `ORDER BY` stays `Chunk.embedding.cosine_distance(vector), Chunk.id`), `api/tests/utils/chat.py` (change: `CHUNK` gets a distance),
  `api/tests/unit/test_chat_prompt.py` / `test_chat_service.py` (change only where they build a `RetrievedChunk`),
  `api/tests/integration/db/test_db_retrieval_service.py` (change: two new tests).
- layer: service.
- test: failing first: a chunk equal to the query has distance 0, an orthogonal one 1, and they come back in that order.
  The existing order, `k` and soft-delete tests pass unchanged (AC3, AC9). A second test: a session factory on a closed
  port gives `ServiceUnavailableError`, and the question is not in the log (AC5, Postgres half; this branch has no test today).
- executed how: `uv --directory api run pytest tests/integration/db/test_db_retrieval_service.py`, then the same script
  again on the changed code before the route is built: the `chunk_id` lists must be identical (AC9), and R3's gate applies
  to the files found (pre-check of 2026-12-10: questions 1 to 4 hit, 5 missed).
- risk: the ordering expression is the baseline's. Only its select list changes; the existing order test guards it.

### R2 — Route, schemas and provider (M)
- files: `api/app/schemas/chat/search.py` (new: `SearchRequest` reusing `Question` from `schemas/chat/chat.py`,
  `SearchResult`, `SearchResponse`), `api/app/dependencies.py` (change: new `get_retrieval_service`; `get_chat_service`
  takes it, so the service is built in one place), `api/app/routers/search.py` (new: `current_account` listed before the
  service; `top_k` falls back to `app_settings`), `api/app/main.py` (change: `search` in `ROUTERS` and `TAGS`),
  `api/openapi.json` (regenerated), `api/tests/integration/http/test_http_search.py` (new),
  `api/tests/integration/http/test_http_service_providers.py` (change only if it lists the providers).
- layer: router, schema, provider.
- test: `get_retrieval_service` overridden with `FakeRetriever`: 200 shape and order; default `k` is the setting, `top_k` is
  passed on; empty list is 200 `[]`; 401 with no retriever call, also with a bad body; parametrized 422 (empty, spaces,
  2001 characters, `top_k` 0 and 21); a `ServiceUnavailableError` is 503. `test_routers_layout.py`,
  `test_response_models.py`, `test_routers_use_service_providers.py` and the chat tests pass unchanged.
- executed how: the test file, `--export-openapi --check`, then R3.
- risk: none known.

### R3 — Run the 5 sample questions on the real corpus (S)
- files: `docs/features/RAG-3.6/verification.md` (new: for each question of the spec the 5 results as source path, heading
  path and distance, plus the chunk and document counts of the database). The loop that calls the API stays in the scratchpad.
- behaviour: `docker compose up -d --build api` (the corpus is already ingested: 6489 live chunks, 193 documents on
  2026-12-10), sign in as `client+d1@example.com`, post each question with no `top_k`. Also one call with `top_k: 20`, one
  without a token, one with an empty question, one with an off-topic question. Then `docker compose logs api` is searched for
  a question and for chunk text (AC7). AC5 by a one-off container with `OLLAMA_EMB` at a closed port
  (`docker compose stop api`, `docker compose run --rm --service-ports -e OLLAMA_EMB=http://host.docker.internal:1 api`,
  then `docker compose up -d api`; no env file is edited). Postgres half: `docker compose stop db`, one search call (503
  `SERVICE_UNAVAILABLE`), `docker compose start db` (a stop, no data is removed). AC9's evidence is R1's
  before-and-after `chunk_id` diff, recorded per question as identical yes or no in `verification.md`; one chat question is
  asked as a smoke test only. Memory (P4): no new service or model; `docker stats` for `api`.
- test: none. Tokens and the password are written as `<redacted>` in the file and the PR (public repo).
- gate: an expected file of questions 1 to 4 missing from its top 5: stop and report; nothing is tuned and no question is
  changed (P2, B4). Question 5 is recorded as a known miss (AC8).
- risk: a miss, see Risks.

### R4 — Docs (S)
- files: `docs/ARCHITECTURE.md` (boundary row, chat flow neighbour "Search", drop "a search endpoint (3.6)" from Planned),
  `docs/DOMAIN_GLOSSARY.md` (Search, distance), `docs/RUNBOOK.md` (the `curl` call), the spec's criteria checked off.
- test: none. executed how: the RUNBOOK command is the one R3 ran.

## Docs to update in this PR
- [ ] docs/features/RAG-3.6/spec.md (acceptance criteria checked off) and verification.md
- [ ] docs/ARCHITECTURE.md
- [ ] docs/DOMAIN_GLOSSARY.md — Search
- [ ] docs/RUNBOOK.md

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| Question 5 misses its file with plain vector search (happened: first rate-limiting chunk at rank 32) | accepted: AC8 asks for 4 of 5; fixing retrieval is Phase 6 work | decided by the maintainer on 2026-12-10 |
| The route hands out stored chunk text to any signed-in account | harmless for the public NestJS docs; wrong once admins upload private files (7.1) | decided 2026-12-10: any signed-in account; the ARCHITECTURE line says so |
| The database plans an exact scan today, not the HNSW index (`EXPLAIN` on 6489 chunks, 17 to 160 ms) | results are exact now; recall could shift if the planner starts using the index as the corpus grows | note it in verification.md; measure in 5.3 and change only as its own run (P2) |

## Assumptions
- Spec open questions 1 to 3 as answered there.
- The route is `/api/v1/search` in its own router file; its schemas are in `schemas/chat/` (retrieval belongs there, `api-project-structure.md`).
- No runtime dependency is added (C2). No library API new to the repo is used.
- Size S/M, well under a day.
