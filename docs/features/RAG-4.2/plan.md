# RAG-4.2 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr - 2026-12-09

Pattern followed: `api/app/routers/account.py` + `get_account_service` in `api/app/dependencies.py` (router takes a service
provider, schema out, errors through `AppError`). Streaming has no precedent in the repo, so the SSE contract is new and ADR-117
records it (rule D1). Library API read with Context7: `fastapi.sse.EventSourceResponse` / `ServerSentEvent`; `ChatOllama(reasoning=...)`
checked in the installed source. Branch: `feat/RAG-4.2-chat-sse`.

## Contract changes
- boundary: new `POST /api/v1/chat/stream`, body `{"question": str}` (trimmed, 1 to 2000 chars), Bearer access token. Additive; no consumer yet
  (4.6). Response `text/event-stream` with events `token {"text"}`, `done {}`, `error {"code"}`. 4.3 will add a `sources` event; unknown events must be ignored by clients.
  Errors before the stream starts use the standard body (401, 422, 503). No new error code (rule 3 of `api-conventions.md`): `SERVICE_UNAVAILABLE` is reused.
- config: `RETRIEVAL_TOP_K` (int, default 5, 1 to 20) in `app/config.py`, and a commented line in `api/.env.example` and `api/.env.development.example`
  (`# RETRIEVAL_TOP_K=5  # frozen baseline (ADR-117); change only as its own eval run`), as `protected-paths.md` asks for a new variable. Examples only; no real `.env*` file is touched.
- behaviour: `create_chat_model` now sets `reasoning=False` (qwen3 would stream its thinking first). Nothing else uses the chat model today.
- data: none; no migration. generated output: `api/openapi.json` via `uv --directory api run python -m app.cli --export-openapi`.

## Requirements (ordered, each independently verifiable)

### R0 — Spike: three unknowns (S)
- files: none in the repo; scratchpad only.
- behaviour: (a) `ChatOllama(model="qwen3:8b", reasoning=False).astream(...)` against the host Ollama yields many chunks, with no `<think>` text,
  and `chunk.content` can be empty; (b) a FastAPI route that does work, then returns `EventSourceResponse(generator)`, sends a 503 when the work
  raises before the return, and an `event: error` when the generator raises after; (c) whether the request's DB connection is still held while the generator runs
  (`get_session` is a yield dependency; its exit comes after the response in current FastAPI) and which fix frees it: closing the session in the route
  after retrieval, or retrieval on its own short-lived session from `app.state.session_factory`.
- gate: (a) fails with think text: add the strip in the chat service and say so in ADR-117. (b) fails: the route yields the events itself and 503-before-stream
  becomes an `error` event only (AC7 is rewritten, plan re-approved). (c) the connection is held for the whole stream: the spike picks the fix that frees it (a session closed in the route, else the own-session variant), R2 and R4 are written to it, and ADR-117 records it.

- **R0 outcome (run 2026-12-09, scratch scripts):** (a) 30 non-empty chunks over 1.6 s after a 6.2 s first token (model load), 2 empty chunks, no `<think>`. (b) An error in a dependency gives a plain 503 before the stream; an exception
  raised inside the SSE generator after the first event kills the connection with no `error` event, so `stream_answer` catches `DEPENDENCY_ERRORS` itself and yields `error`. (c) A yield-dependency session stays open until the stream ends.
  Chosen design: retrieval is a **dependency** (`retrieved_chunks`, shares the `ChatStreamRequest` body with the route, depends on `current_account` so 401 comes first), and `RetrievalService` takes the `async_sessionmaker` and
  opens its own session per search, so the route never depends on `get_session` and holds no connection while the model generates. `ChatService.retrieve` is therefore `RetrievalService.search`, called by that dependency. ADR-117 records the deviation from "service over `AsyncSession`", as ADR-110 did for `HealthService`.

### R1 — Setting, model option and prompt builder (S)
- files: `api/app/config.py` (change: `retrieval_top_k`), `api/.env.example` and `api/.env.development.example` (change: one commented line each), `api/app/core/llm.py` (change: `reasoning=False`), `api/app/services/chat_prompt.py` (new: pure
  `build_messages(question, chunks) -> list[BaseMessage]`, `NOT_FOUND_TEXT`), `api/tests/unit/test_chat_prompt.py` (new), `api/tests/unit/test_llm.py` (change: one assertion), `api/tests/unit/test_config.py` (change: bounds).
- layer: core config and a pure service module (no I/O).
- test: parametrized: chunks present / one chunk / heading path shown; the system text carries the "only from the context, otherwise say not found in the docs" rule; the question is the last human
  message; `retrieval_top_k` rejects 0 and 21; the chat model has `reasoning` False.
- executed how: `uv --directory api run pytest tests/unit/test_chat_prompt.py`, lint, mypy.
- risk: none.

### R2 — Retrieval service (M)
- files: `api/app/services/retrieval.py` (new: `RetrievedChunk` dataclass `{chunk_id, source_path, heading_path, content}`; `RetrievalService(session, embeddings)`, `search(question, k)`:
  `aembed_query`, then `ORDER BY embedding <=> :v LIMIT :k` over `chunks` joined to `documents`, both `deleted = false`; maps only the errors in `DEPENDENCY_ERRORS` (`app/core/health.py`, ADR-110) to `ServiceUnavailableError`; any other exception is a bug and stays a logged 500),
  `api/tests/integration/db/test_db_retrieval_service.py` (new), `api/tests/utils/` (change only if a vector helper is missing: reuse `test_db_chunk_models.py` helpers first).
- layer: service over `AsyncSession` (flush-only; it only reads), per `api-conventions.md` 1 and 2. Embeddings are the injected boundary (a hand-written fake that returns fixed 1024-d vectors).
- test: real Postgres (testcontainers): nearest first; `k` caps the result; a soft-deleted chunk and a chunk of a soft-deleted document are excluded; empty table gives `[]`;
  an embeddings failure gives `ServiceUnavailableError` and carries no question text.
- executed how: the DB test above; R6 repeats it with real bge-m3 vectors.
- risk: the `<=>` operator and `cosine_distance` on the installed `pgvector` type; R2's test is the cheapest check. `docs/` of pgvector-python read with Context7 before writing.

### R3 — Chat service and its streaming behaviour (M)
- files: `api/app/services/chat.py` (new: `ChatService(retrieval, model, top_k)` with two steps. `async retrieve(question) -> list[RetrievedChunk]`: the route awaits it before any byte is sent, so a failure is a 503.
  `stream_answer(question, chunks) -> AsyncIterator[str]`: pure generation, takes no session; empty `chunks` yields `NOT_FOUND_TEXT` and makes no model call,
  else `model.astream(build_messages(...))`, skip empty content, always close the model stream on cancel), `api/tests/unit/test_chat_service.py` (new, fakes in the file or `conftest.py`).
- layer: service; the retriever and the model are injected, so no database or Ollama in the unit test.
- test: tokens come out in order; the first token is yielded before the fake model finishes (a fake that waits on an `asyncio.Event`); `stream_answer` with `[]` yields the fixed text and the fake model records zero calls; `retrieve` passes `top_k` to the retriever;
  empty model chunks are skipped; cancelling the iterator closes the fake stream; a `DEPENDENCY_ERRORS` model error surfaces as `ServiceUnavailableError` without the question in its message or log (`caplog`), and an unexpected exception (for example `ValueError`) is not mapped to it.
- executed how: unit test; R6.
- risk: holding a DB connection during generation (R0c). `stream_answer` takes chunks as plain data, so no session is needed after `retrieve`; the fix is the one R0c picks.

### R4 — Route, schemas and provider (M)
- files: `api/app/routers/chat.py` (new: `router.tags == ["chat"]`; `POST /chat/stream`: `Depends(current_account)` listed before the service, `chunks = await service.retrieve(...)`, then returns `EventSourceResponse` over `stream_answer(question, chunks)`, with the R0c fix between the two), `api/app/schemas/chat.py` (new: `ChatStreamRequest`,
  `TokenEvent`, `ErrorEvent`), `api/app/dependencies.py` (change: `get_chat_service`, `get_retrieval_service`, models built once per app from settings and kept on `app.state`),
  `api/app/main.py` (change: add `chat` to `ROUTERS` and a `{"name": "chat", ...}` entry to `TAGS`, which `test_routers_layout.py` checks; store the chat model and embeddings on `app.state` if that is where the queue lives), `api/openapi.json` (regenerated),
  `api/tests/integration/http/test_http_chat_stream.py` (new), `api/tests/unit/test_routers_use_service_providers.py` and `api/tests/unit/test_routers_layout.py` (existing, must pass unchanged).
- layer: router, schema, provider.
- test: with `dependency_overrides` on `get_chat_service` (the precedent is `test_http_service_providers.py`): 401 without token; 422 for empty, whitespace and 2001 chars; 200 `text/event-stream`;
  events parsed in order `token…`, `done`; the first event is read while the fake still waits (streaming, AC1); a model error after the first token gives `error` and no `done`; a `retrieve` error gives 503 with the standard body and no stream; an empty `retrieve` gives the fixed text and `done`.
- executed how: `uv --directory api run pytest tests/integration/http/test_http_chat_stream.py`, `uv --directory api run python -m app.cli --export-openapi --check`, then R6.
- risk: middleware that buffers. `BodyLimit`, `SecurityHeaders` and `RequestId` are pure ASGI (checked in their docstrings); R6 shows it live, behind the real stack.

### R5 — ADR and docs (S)
- files: `docs/decisions/ADR-117-chat-stream-sse.md` (new), `docs/ARCHITECTURE.md`, `docs/DOMAIN_GLOSSARY.md`, `docs/RUNBOOK.md`, `docs/features/RAG-4.2/spec.md` (ACs checked).
- test: none. executed how: links and commands in the docs are the ones R6 ran.

### R6 — Run it and record the evidence (M)
- files: none committed; a scratch script in the scratchpad inserts 5 to 10 NestJS passages with real bge-m3 vectors into the dev database (two `documents` whose `source_path` starts with `scratch/rag-4.2/`, so they cannot clash with the real corpus paths of 3.4; soft-deleted at the end after the maintainer confirms, rule C4).
- behaviour: `docker compose up -d --build api`; sign in with `curl` as `client+d1@example.com`; `curl -N -H "Authorization: Bearer <redacted>" -d '{"question":"How do I create a guard in Nest?"}' …/chat/stream | while read l; do date +%T.%N; echo "$l"; done`
  shows token events spread over time (AC1, AC2) and a grounded answer (AC3); an off-topic question on an empty `chunks` table (before inserting) shows AC5; no token, empty question (AC6); `docker compose stop` is not used for Ollama,
  so AC7 has two extra runs: `OLLAMA_EMB` at a closed port gives the 503 `SERVICE_UNAVAILABLE` body, and `OLLAMA_LLM` at a closed port with chunks present gives an `error` event and no `done`.
  The repo is public (AGENT_TOOLING): in the PR body the sign-in request and response show the seeded password and every token as `<redacted>`.
  Both override the variable with `-e` on a one-off container (`docker compose stop api`, then `docker compose run --rm --service-ports -e OLLAMA_EMB=http://host.docker.internal:1 api`; `-e` beats `env_file`, a shell variable would not),
  and `printenv` in that container shows the value first; no `.env*` or compose file is edited, and `docker compose up -d api` brings the normal service back. If a run cannot be made, that half is listed under "Not verified"; an `error` event after a first token stays proved by R4's test. Kill `curl` mid-answer and read the `api` log for the stop (AC10); `docker compose logs api | grep` for the question text finds nothing (AC8). Memory (P4): `docker stats` for the `api` container, and the host cost, where qwen3:8b and bge-m3 live (ADR-108): `ollama ps` and `vm_stat` before and during a stream; both go in the PR.
- gate: Docker or Ollama unavailable: AC1 to AC10 go under "Not verified" and the ticket is not called done (B1). The run against the real corpus is "Not verified" until 3.4 lands.

## Docs to update in this PR
- [ ] docs/features/RAG-4.2/spec.md (acceptance criteria checked off)
- [ ] docs/ARCHITECTURE.md: key flow "Chat" (route, retrieval, Ollama, SSE), the API-to-Ollama row (chat model now streamed), the "Planned" paragraph (SSE chat built, no persistence)
- [ ] docs/DOMAIN_GLOSSARY.md: Chat stream (events `token`, `done`, `error`)
- [ ] docs/decisions/ADR-117: POST + SSE via `fastapi.sse`; event names; reasoning off; top-k 5 and the prompt as frozen baseline settings (P2); stateless until 4.4; rejected: WebSocket, GET + `EventSource`, streaming plain text, LangChain chains/LCEL (hides the steps, goal 1)
- [ ] docs/RUNBOOK.md: how to call the stream with `curl -N`

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| `chunks` is empty, so answer quality cannot be judged on the real corpus | AC3 proved only on a few passages; the baseline is not meaningful until 3.4 | Named in "Not verified"; R6 uses hand-picked passages |
| qwen3:8b plus bge-m3 on a 16 GB host: first token slow or memory tight with the stack running (P4) | the "tokens as generated" claim looks false if the first token takes a minute | R0a measures time to first token; `docker stats` in R6 |
| FastAPI's SSE keeps the DB session or hides a mid-stream error | pool exhaustion or a silent truncated answer | R0b and R0c |

## Assumptions
- Spec open questions 1 to 6 are answered as written there; 1 and 6 need the maintainer's eye at approval.
- The system prompt wording is mine; it is a baseline setting and is frozen by 5.6, not tuned here (P2).
- Estimates: R0 S, R1 S, R2 M, R3 M, R4 M, R5 S, R6 M; about a day, so no escalation under F2 for size. F2 does not apply otherwise: the route reuses the existing Bearer dependency and adds no auth decision.
- `langchain-ollama` is already a dependency (ADR-110); no package is added (C2). `fastapi.sse` is in the installed FastAPI.
