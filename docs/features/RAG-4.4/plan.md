# RAG-4.4 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr · 2026-12-10 

Pattern followed: `api/app/services/chat/retrieval.py` (a service with its own short session, so the stream holds no
connection, ADR-117), `api/app/routers/chat.py` (the stream) and `api/app/core/pagination.py` (`Page`, `page_params`)
for the two lists. Tables: ADR-113, unchanged. Branch: `feat/RAG-4.4-chat-history` from `main`.

## Contract changes
- boundary: `POST /api/v1/chat/stream` takes an optional `session_id`; `done` goes from `{}` to `{"session_id"}`; new
  404, and 503 or an `error` event when storing fails. New `GET /api/v1/chat/sessions` →
  `Page[{id, title, created_at, updated_at}]` and `GET /api/v1/chat/sessions/{session_id}/messages` →
  `Page[{id, role, content, created_at, sources: [{source_path, headings}]}]`. Additive; no consumer yet (4.6).
- data: first writes to `chat_sessions`, `chat_messages`, `chat_message_sources`. No migration, no config.
- generated output: `api/openapi.json`, with `uv --directory api run python -m app.cli --export-openapi`.

## Requirements (ordered, each independently verifiable)

### R1 — Store and read turns (M)
- files: `api/app/services/chat/chat_history.py` (new), `api/app/services/chat/chat_sources.py` (change: the
  "distinct file and heading path, order kept" step becomes a function both uses call),
  `api/tests/integration/db/test_db_chat_history_service.py` (new), `api/tests/unit/test_chat_sources.py` (change).
- layer: service. `ChatHistoryService(session_factory)` owns one short session per call and commits itself, a stated
  departure from "services flush, routes commit" (as `SqlDocumentStore`; ADR-124).
  - `require_session(account_id, session_id | None)`: 404 for a session that is not a live session of this account.
  - `record_turn(account_id, session_id | None, question, answer, chunk_ids) -> session_id`: one transaction. A new
    session gets `title = question[:80]`. For an old one `updated_at` is set **first**, which locks the row, so
    concurrent turns cannot interleave their `seq`. Question flushed before the answer. The update matches only a live session of the account; none → `NotFoundError`.
  - `list_sessions(account_id, params)`: live, own, `updated_at` desc then `id`; sort allow-list `created_at`, `updated_at` (the response field names).
  - `list_messages(account_id, session_id, params)`: live messages by `seq`; sources of the page in one query, by
    `rank`. Filters the flag of messages and source rows, **not** of chunks and documents (spec Q3, `# WHY:` there).
    Empty sort allow-list. Postgres unreachable → `ServiceUnavailableError`.
- test: real Postgres: new and continued session; order; rank and not-found (no rows); another account, soft-deleted
  session, deleted account; sources of a soft-deleted chunk still listed; a failed insert leaves no session behind;
  two concurrent `record_turn` calls on one session give question, answer, question, answer, made deterministic
  as `tests/utils/locks.py` does (hold the first after its update, `wait_for_a_lock_waiter`, release) and shown to
  fail with the update moved after the inserts.
- executed how: `uv --directory api run pytest tests/integration/db/test_db_chat_history_service.py tests/unit/test_chat_sources.py`.
- risk: the lock order; the concurrency test shows it.

### R2 — The stream stores the turn (S)
- files: `api/app/schemas/chat/chat.py` (change: `session_id: str | None`, `DoneEvent.session_id`),
  `api/app/dependencies.py` (change: `get_chat_history_service`, and `live_account`:
  `current_account` plus a live-account lookup, 401 `HTTPException` with the Bearer challenge as `GET /account`,
  on the service's own short session so the stream holds none), `api/app/routers/chat.py` (change),
  `api/tests/utils/chat.py` (change: `FakeHistory`), `api/tests/integration/http/test_http_chat_stream.py` (change).
- layer: schema, provider, router. `retrieved_turn` depends on `live_account` and calls `require_session` before `retrieve`. The two read routes of
  R3 depend on `live_account` too. `POST /search` stays token-only (maintainer's decision, ADR-124). After the last token:
  `record_turn` (chunk ids only when `service.sources(...)` is not empty), then `sources`, then `done`;
  an `AppError` from it (503, or 404 if the session is gone) yields `error` with that code and returns.
- test: existing assertions extended with `session_id` (none removed or loosened); new: 404 starts no stream and
  embeds nothing; a given `session_id` is passed through; not found records no chunk ids; model error records nothing;
  client leaving records nothing; a failing store (503 or 404) gives `token`s then `error` with that code.
- executed how: `uv --directory api run pytest tests/integration/http/test_http_chat_stream.py`.
- risk: none.

### R3 — The two read routes (S)
- files: `api/app/schemas/chat/history.py` (new), `api/app/routers/chat.py` (change), `api/openapi.json`
  (regenerated), `api/tests/integration/http/test_http_chat_history.py` (new).
- layer: schema, router (responses document 401, 404, 503; `SourceItem` reused).
- test: real app, auth and Postgres, fake retriever (over chunks that exist) and model: ask twice, then list sessions
  and messages (AC1 to AC4); a second account gets 404 and an empty list; no token 401; a soft-deleted
  account with a still-valid token gets 401 on the stream and both lists; `limit` and `offset`.
- executed how: `uv --directory api run pytest tests/integration/http/test_http_chat_history.py tests/unit/test_openapi_stale.py tests/unit/test_response_models.py tests/unit/test_routers_use_service_providers.py`.
- risk: none.

### R4 — ADR and docs (S)
- files: the list under "Docs to update". test: none. executed how: the RUNBOOK commands are the ones R5 runs.

### R5 — Run it and record the evidence (S)
- how: `docker compose up -d --build api ingest` (RUNBOOK; ingest the corpus first if `documents` is empty). Sign in
  as the seeded client; `curl -N` a covered question, then a second with the returned `session_id`, then an off-topic
  one; `docker compose restart api` (the reload); read both GET routes and compare with the streams. Count the source
  rows in `psql`. Repeat the read as the seeded admin: 404. Search `docker compose logs api` for a phrase of a
  question and of an answer: none. Tokens and password `<redacted>` in the PR body.
- AC9: the diff touches neither `chat_prompt.py` nor the top-k and model settings; `test_chat_prompt.py` unchanged.
- gate: `ruff check`, `ruff format --check`, `mypy`, full `pytest`. Without Docker or Ollama: "Not verified", not done.

## Docs to update in this PR
- [x] docs/features/RAG-4.4/spec.md (acceptance criteria checked off)
- [x] docs/ARCHITECTURE.md: data truth (the chat tables are written), boundary row, flows 5 and 6, "Planned"
- [x] docs/DOMAIN_GLOSSARY.md: "Chat stream" now stores; "Chat session" gains its title and owner rule
- [x] docs/RUNBOOK.md: `session_id` and the two GET routes
- [x] docs/decisions/ADR-124: turn saved whole after the answer; session made implicitly, id in `done`; own short
      sessions; owner only, 404; history not in the prompt; sources outlive re-ingestion. Chat routes reject a deleted account, `/search` does not. It names what it replaces in
      ADR-117 (`done` was `{}`, the chat was stateless), and the exception to `api-conventions.md` rule 4. Rejected: save the question
      first, a create-session route, the id in a first event, a request session held through the stream.
- [x] docs/decisions/ADR-117: an "Amended by ADR-124" note; the same in ADR-113 (readers and the `deleted` flag)
- [ ] Scope breakdown doc: set 4.4 status once the PR is merged (by the maintainer or on request)

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| 4.5 is being built in another worktree and will touch the same chat files and take ADR-123 (it did, so this decision is ADR-124) | merge conflict, number clash | check `git log main..VolodymyrTymets/4.5` before the PR; renumber the ADR, rebase on whatever merges first |
| Saving delays `sources` and `done` | slightly later end of stream | R5 timings |
| A client that loses the connection after the save but before `done` never learns the session id | an orphan-looking chat | it still shows in the sessions list |

## Assumptions
- Spec open questions 1 to 6 are answered as written there; 1 to 4 need the maintainer at approval.
- No dependency added (C2). Memory (P4): rows of text only, no new service or model.
- `search` from `page_params` is accepted and ignored on these two lists.
- Estimates: R1 M, the rest S; under a day.
