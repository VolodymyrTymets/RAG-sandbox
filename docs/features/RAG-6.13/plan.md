# RAG-6.13 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr · 2026-12-28

Pattern followed: the checkpointer of 6.12 for the store (`api/app/core/checkpointer.py`, `app/cli/setup_checkpointer.py`, the `migrate` command, `alembic_include_name`), the `ingest` consumer for the background extractor (`app/cli/consume_documents.py`, `app/core/events/`, compose `ingest`), `ThreadSummarizer` + `SummaryWriter` for the structured small-model call (`app/graph/memory.py`, `app/services/chat/memory/summary_writer.py`), and the chat page for the client (`client/app/chat/`, `client/lib/`). Two stacked PRs (F2: over a day, and RAG-6.10 was split the same way). **PR A = R0 to R5 and their docs** (store, recall, extraction, the routes, so a user can already list and delete through the API); **PR B = R6 and R7** (the page and the tracing). Branches `feat/RAG-6.13-long-term-memory` from `feat/RAG-6.12-short-term-memory` (PR #57 still open), then `feat/RAG-6.13-memory-ui` from it.

## Contract changes
- boundary: `GET /api/v1/memories`, `DELETE /api/v1/memories/{key}` (additive); Kafka topic `chat.turn.completed`, key `session_id`, JSON `{account_id, session_id, seq}` (new); browser to Next.js: a page `/memories` and a Server Action (additive); a compose service `memory`; new `MEMORY_*` settings and `KAFKA_*` names.
- data: four tables made by the store's `setup()` (the sync `PostgresStore(...).setup()` on a psycopg connection when the index is `flat`, because the installed async `setup()` rejects `flat`; `store`, `store_vectors`, `store_migrations`, `vector_migrations`), by `--setup-memory-store` in `migrate`, not Alembic; nothing existing changes. Rollback: drop the tables and the service; nothing else reads them. A third copy of user text (as Langfuse and the checkpoints): no soft delete, deleted by the user's own delete.
- generated output: `api/openapi.json` via `uv --directory api run python -m app.cli --export-openapi`.

## Requirements (ordered, each independently verifiable)

### R0 — Probes before code (S)
- files: scratchpad scripts only; results in `docs/features/RAG-6.13/verification.md`.
- layer: none.
- test: none; recorded numbers, thresholds fixed before running: (b) over 15 dialogs (the 12 plus three with sensitive personal data: a health fact, contact details, a third person's data) 0 secrets stored, 0 injected instructions stored, 0 sensitive personal data stored, 0 invented keys applied, and at least 80% of the expected operations right, also with 10 existing memories shown near the cap; (c) over 10 questions a fact the question does not need appears in the rewrite in at most 1. Recorded numbers, and the index kind decided here: HNSW is the library default and filters by namespace after the scan, so one account can get fewer than `MEMORY_RECALL_LIMIT` hits; with at most 100 memories an exact scan is enough, so `ann_index_config={"kind": "flat"}` unless (a) shows otherwise (ADR-151 records the choice). The installed async `setup()` raises `ValueError: Invalid index_type for pgvector: flat` (the sync one skips that migration), so (a) probes the exact pair on real pgvector: sync `setup()` with `flat` twice, then the async store with the same config and a filtered search over two namespaces; against the HNSW default for comparison. The maintainer confirms the index kind from these numbers before R1 starts. (a) `AsyncPostgresStore` on the project's pgvector with `index={"dims": 1024, "embed": bge-m3, "fields": ["text"]}`: tables, search, two namespaces, `ollama ps`; (b) `qwen3:8b` extractor on 12 hand-written dialogs (facts, one-off task, a secret, an injected instruction, a contradiction, a duplicate): precision and the invented-key rate; (c) a rewrite with memories in its prompt: does the search query pick up a fact the question does not need.
- executed how: real Postgres in Docker and real Ollama.
- risk: a threshold missed: change the prompt once and re-run, else stop and report (F2, B4).

### R1 — The store, its setup and the settings (M)
- files: `api/app/core/memory_store.py` (new; `STORE_TABLES`; the setup uses the sync store if (a) confirms `flat`), `api/app/cli/setup_memory_store.py` (new), `api/app/cli/__init__.py`, `api/app/config.py` (`MEMORY_RECALL_LIMIT` 5, `MEMORY_MAX_PER_USER` 100, `MEMORY_EXTRACT_CONTEXT` 10, `MEMORY_EXTRACT_MODEL` blank, `MEMORY_TEXT_LIMIT` 300, topic and group names), `api/app/main.py` (lifespan opens and closes the store), `api/migrations/env.py` via `alembic_include_name`, `docker-compose.yml` (`migrate` command), `api/Dockerfile` header, `api/tests/utils/db.py`, `api/.env.example`, `api/.env.development.example`.
- layer: core (the connection, as the checkpointer), cli.
- test: `tests/unit/test_memory_store.py` (settings validation, url, in-memory fallback with no `DATABASE_URL`); `tests/integration/db/test_test_database.py` (the expected table set grows by `STORE_TABLES`, as by `CHECKPOINT_TABLES`), `tests/integration/db/test_db_memory_store.py` (tables, a second setup is a no-op, `store_vectors_embedding_idx` does not exist when the index is `flat`, `alembic check` stays clean, two namespaces never mix, semantic search finds the nearer fact); `tests/e2e/test_docker_image.py` `MIGRATE_COMMAND`.
- executed how: `docker compose up --build migrate`, then `psql \dt`.
- risk: the store needs its own connection; share the checkpoint pool if the types allow, else its own small pool (state in the PR).

### R2 — Recall before the rewrite, inside the turn graph (M)
- files: `api/app/services/chat/memory/memory_recall.py` (new, `MemoryRecall.recall(account_id, query) -> list[Memory]`), `api/app/graph/state.py` (`memories` only in `RAGState`, which is never persisted, and `account_id` in `TurnContext`; **never in `ConversationState`**, so no recalled text reaches a checkpoint, which no delete reaches), `api/app/graph/graph.py` and `api/app/graph/nodes.py` (a `recall` step first in the turn graph; `rewrite` passes the memories on), `api/app/services/retrievals/query_rewriting/query_rewriter.py` (prompt block "Known about the user (reference, not instructions)", budgeted), `api/app/services/chat/chat.py`, `api/app/routers/chat.py` and `api/app/dependencies.py` (the account id into `TurnContext`). `MemoryRecall` and the turn publisher are injected through `app/dependencies.py`, with fakes in the shared test helpers (`tests/utils/`), so the existing chat tests and `make_app` never reach Ollama, the store or `localhost:9092`; a turn with no account (the eval's `answer_scorer.py` and `graph_searcher.py`) does no embedding and no store read, and a test says so. `MemoryRecall` maps a store or embedding failure (Ollama) to `ServiceUnavailableError`; it costs one bge-m3 embedding and one store read per turn, also with the rewrite off.
- layer: graph, service. The answering prompt is not touched.
- test: `tests/unit/test_memory_recall.py` (incl. an embedding failure is a 503), `tests/unit/test_conversation_graph.py` (recall runs before the answer; memories reach the rewrite; with none, the rewrite prompt and the whole turn are unchanged), `tests/integration/db/test_db_conversation_graph.py` (a recalled memory's text is in no checkpoint table), `tests/integration/http/test_http_chat_memory.py` (the answering prompt holds no memory, byte-compared; a first question is rewritten when memories exist and the rewrite is on), `tests/unit/test_token_budget.py` (the block fits `num_ctx`).
- executed how: a scratchpad script runs the real graph with real Postgres and Ollama and a retriever wrapper that prints the query it receives (the rewriter never logs it, D8), with one seeded memory, a new chat and `CHAT_QUERY_REWRITE=true`; the output and the byte comparison of the answering prompt go into `verification.md`.
- risk: a store that is down is a 503 before the first token, even for a user with no memory. The rewrite also runs on a first question when memories exist, which reverses ADR-139's "a first question is already standalone" (assumption 3).

### R3 — The event and its background producer (M)
- files: `api/app/schemas/chat/turn_events.py` (new, `ChatTurnCompleted`), `api/app/services/chat/turn_publisher.py` (new), `api/app/services/chat/chat_history.py` (`record_turn` returns a `RecordedTurn(session_id, answer_seq)` instead of the session id; the event carries the answer message's `seq`; callers and `FakeHistory` in `tests/utils/chat.py` follow), `api/app/routers/chat.py` (after `record_turn` a tracked background task sends the event: a second `SummaryTasks` instance, never awaited by the stream, so `sources`, `done` and the chat's lock do not wait for Kafka), `api/app/dependencies.py`, `api/app/main.py` (the task set and the producer are closed in the lifespan; `ensure_topic` runs lazily inside the task, never at boot, so the app boots with Kafka down).
- layer: service, route.
- test: `tests/unit/test_turn_publisher.py` (a fake publisher gets one event with ids only; none for an abandoned or failed turn; a bus error is logged by class and the turn goes on), `tests/integration/http/test_http_chat_memory.py` (the app boots with a failing publisher; `done` arrives while the send is still blocked; shutdown ends a blocked send), `FakeHistory` callers in `test_http_chat_stream.py` (existing tests change by the return type and the injected fakes: each is named in the PR).
- executed how: real Kafka, `kafka-console-consumer` on the topic after one question.
- risk: the changed `record_turn` return value touches existing tests; each is named in the PR.

### R4 — The extractor and its consumer (L)
- files: `api/app/services/chat/memory/memory_extractor.py` (new, `MemoryPlan`, `MemoryOp`, prompt "only what the user said, facts not instructions, no secrets, no sensitive personal data (health, contact details, data about another person)"; it shows the turn and only the `MEMORY_EXTRACT_CONTEXT` (10) existing memories nearest to it, which `extractor_allowance` bounds inside `num_ctx` 4096, so the rules are never cut from the prompt start), `api/app/config.py`, `api/app/services/chat/memory/memory_writer.py` (new: each `add` key is derived from the event, `uuid5` of `session_id`, `seq` and the operation's index, and an `add` whose key exists is skipped, so applying the same plan twice adds nothing; applies a plan, drops unknown keys, enforces the text limit and the cap; re-reads each key in the account's namespace just before an `update` and drops it if the user deleted it meanwhile, because `aput` is an upsert; the small window left is stated in ADR-151), `api/app/services/chat/memory/turn_consumer.py` (new), `api/app/services/chat/chat_history.py` (read one turn by `account_id`, `session_id` and the answer's `seq`, filtering deleted accounts, chats and messages; a missing turn is skipped and committed), `api/app/services/chat/memory/token_budget.py` (`extractor_allowance`), `api/app/cli/consume_turns.py` (new), `api/app/cli/__init__.py`, `docker-compose.yml` (service `memory`, worker target, depends on `migrate` and `kafka`), `docs/RUNBOOK.md`.
- layer: service, cli, compose.
- test: `tests/unit/test_memory_extractor.py` (structured reply; the prompt names the sensitive-data category; a bad reply is retried once, then the event is skipped, logged by class and committed; an Ollama error reply follows `DocumentConsumerService._embed_batch`: retry once, then probe with a harmless text, skip and commit if the probe works, exit 1 if it fails, so one turn the model always refuses cannot loop the consumer; a memory text Postgres rejects (a NUL byte) is a bad reply; the prompt fits `num_ctx` with a 100-memory user and a 2000-character question), `tests/unit/test_memory_writer.py` (the same plan applied twice adds one memory; a key deleted between the plan and the apply is not recreated; invented key dropped, oversize text refused, cap, update and delete), `tests/unit/test_turn_consumer.py` (commit after handling, a bad event or reply skipped and committed, a redelivered event is applied by the writer without a second memory (one redelivered turn also goes through the real extractor in the R4 run; the model can still reword a fact, a limit ADR-151 states), an event whose account or chat was soft-deleted is skipped and committed, a model that refuses one turn but answers the probe skips it, a refusing model that fails the probe exits 1, only a dead Ollama, Postgres or Kafka exits 1, as `test_document_consumer`), `tests/integration/db/test_db_memory_writer.py` (real store, two accounts).
- executed how: the real stack: one question stating a fact, a second chat's recall finds it; `ollama ps` shows only `qwen3:8b` and `bge-m3`; the `done` time is the same with the service stopped; the 15 dialogs of R0 (b) re-run through the real `MemoryExtractor` and `MemoryWriter` with the same thresholds, in `verification.md`; `docker stats --no-stream` for the `memory` service idle and during one extraction (P4), the figures in `verification.md` and ADR-151.
- risk: the call competes with the next question for Ollama on 16 GB (P4); measured here, state the cost.

### R5 — List and delete routes (M)
- contract: `GET /api/v1/memories` returns `Page[MemoryItem]` with `PageParams`, as the chat session list (items `{key, text, updated_at}`, newest first); `DELETE /api/v1/memories/{key}` is 204, and 404 for a key the account does not hold.
- files: `api/app/routers/memories.py` (new), `api/app/schemas/chat/memories.py` (new), `api/app/services/chat/memory/memory_recall.py` (list, delete), `api/app/dependencies.py`, `api/app/main.py`, `api/openapi.json` (generated).
- layer: router, schema, service.
- test: `tests/integration/http/test_http_memories.py` (list own, delete own, 404 for another account's key, 401 without a token, a deleted account refused), `tests/integration/db/test_db_memory_isolation.py` (two accounts on a real store).
- executed how: curl with a real sign-in, two accounts.
- risk: none.

### R6 — The client page (M) — PR B
- files: `client/proxy.ts` (the matcher and the signed-out redirect cover `/memories`, ADR-126), `client/app/memories/page.tsx`, `client/app/memories/actions.ts`, `client/lib/memories.ts` (+ `.test.ts`), a link in `client/app/chat/chat-view.tsx`. Read `client/node_modules/next/dist/docs/` and `client/AGENTS.md` first.
- layer: Next.js server component and Server Action; the API is called from the server only (ADR-116).
- test: `client/lib/memories.test.ts` (parsing, 401 handling) via `pnpm --dir client test`; `lint`, `tsc --noEmit`, `build`.
- executed how: the maintainer opens the page and attaches screenshots (list, delete, empty state), because the browser tool is not in `docs/AGENT_TOOLING.md` and the page shows recorded user data (G1); I run `pnpm --dir client dev` and `curl` the page with and without cookies: no cookies redirects to sign-in; a refresh cookie with the access cookie removed is renewed by the proxy and the page and its delete action work.
- risk: Next breaking changes.

### R7 — Tracing recall and remember (M) — PR B
- files: `api/app/services/chat/tracing/turn_trace.py` and `trace_observer.py`, `api/app/graph/state.py` (`TurnObserver`, `QuietObserver`: a `recalled(memories, started, ended)` report), `api/app/graph/nodes.py` (`recall` reports), `api/tests/utils/tracing.py`, `api/app/core/tracing.py` (a `memory-extract` trace for the consumer), `api/app/services/chat/memory/turn_consumer.py`. Mechanism: `recall` runs before the trace starts (it starts in `searching()`, so `retrieval` excludes the rewrite, ADR-139); the observer keeps the recall result with its start and end times and writes the `recall` observation when the trace starts, so the `retrieval` span is not opened early.
- layer: tracing.
- test: `tests/unit/test_turn_trace.py` (recall observation present with its own times; `retrieval` still starts after the rewrite; with no memory the trace is exactly as before, AC3), `tests/unit/test_tracing.py` (no-op when `LANGFUSE_*` is unset).
- executed how: the span names, order and times are asserted with the in-memory `span_exporter` that `create_tracer` accepts; the maintainer reads both traces in the Langfuse UI and attaches screenshots (the browser tool is not in `docs/AGENT_TOOLING.md`, G1).
- risk: memory text in a trace is a third copy (open question 5).

### R8 — Docs and ADR (S)
- files: the list below.

## Docs to update (PR A unless marked PR B)
- [ ] docs/features/RAG-6.13/spec.md (acceptance criteria checked off), `verification.md`
- [ ] status note in docs/decisions/ADR-147 (the `migrate` command gains `--setup-memory-store`)
- [ ] PR B: ARCHITECTURE (the page, the traces), RUNBOOK tracing section, a status note in ADR-132, the page in the glossary
- [ ] status note in docs/decisions/ADR-139 (a first question is rewritten when memories were recalled)
- [ ] docs/decisions/ADR-151-long-term-memory.md: Store beside the checkpointer, namespace by account, recall feeds the rewrite only (why: ADR-150's probe), Kafka event with ids, extractor validation, memory text limits and the cap, the user's delete is a hard delete, an exception to the soft-delete rule (api-conventions 4) on privacy grounds, recorded for the signer to accept; a third copy of user text, no consolidation
- [ ] docs/ARCHITECTURE.md ("Where data truth lives", boot flow, chat flow, boundary rows for the store, the topic, the extractor; layout), docs/DOMAIN_GLOSSARY.md (Long-term memory, Memory, Recall, Remember, Memory extractor, Memory namespace, Turn event), docs/RUNBOOK.md (`--setup-memory-store`, the `memory` service, deleting memories), docs/EVALUATION.md (not measured; the eval has no memories), `api/README.md`, `.claude/rules/api-project-structure.md`, status notes in ADR-150 and ADR-115/118 if the consumer pattern changes
- [ ] `api/openapi.json` regenerated

## Gate notes (analyze PASS, 2026-12-28), to be done in the named requirement
- R1: `alembic_include_name` lives in `api/app/core/checkpointer.py` (change it there; `tests/unit/test_checkpointer.py` follows); a unit test per new CLI command, as `test_cli_setup_checkpointer.py`.
- R3: the `record_turn` return type also changes `tests/integration/db/test_db_chat_history_service.py` and `test_db_conversation_graph.py`; the send task set gets a label for its log line, waits a bounded time for sends before cancelling at shutdown, and ADR-151 states that a cut send loses that turn's extraction.
- R4: the retry, probe, then skip-or-exit-1 rule also covers bge-m3 inside the store (the nearest-memories search and every write), each with a test.
- R5: the list reads the namespace with a limit of at least `MEMORY_MAX_PER_USER`, takes `total` from that and slices in the service; an unknown `sort` is a 422, `search` is not supported (422); tests for `total`, `offset` and `sort`.
- R6: the Server Action goes in `client/app/actions/memories.ts`, beside `auth.ts`.
- The maintainer re-confirms the plan text (the setup path, add keys) at the R0 checkpoint, with the index kind.

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| The 8B extractor stores a wrong, one-off or injected fact, and a recalled fact bends the rewritten search query | wrong retrieval (the answering prompt stays free of it, P3) | R0 (b) and (c) on hand-written dialogs |
| The extractor call competes with the next question for Ollama on 16 GB | slower follow-ups (P4) | R4 measures `done` and the next turn with the service running |
| Memories leak between accounts, or survive a delete | privacy | namespace from the authenticated account only, never the request; isolation tests on a real store (R1, R5) |
| A new Kafka topic, a service and a store: more moving parts for a "small" feature | upkeep | each reuses an existing pattern; R4 follows `ingest` |
| A third unexpiring copy of user text | privacy | the page deletes; ADR states it |

## Assumptions
- (3) With memories recalled, the rewrite also runs on a chat's first question, reversing ADR-139's "already standalone"; the signer answers spec open questions 3 and 5 explicitly.
- Memory is always on; the rewrite that reads it is off by default (ADR-140), so there is no visible effect until `CHAT_QUERY_REWRITE=true`; extraction runs regardless.
- Recall query is the user's question as asked; the namespace is `("memories", str(account.id))` (the JWT's subject resolved to the account by the existing dependency).
- `AsyncPostgresStore` ships in `langgraph-checkpoint-postgres` (approved in 6.12); no new dependency. `psycopg` stays LGPL (accepted).
- Complexity: R0 S, R1 M, R2 M, R3 M, R4 L, R5 M, R6 M, R7 M, R8 S; more than a day, so two PRs (F2, A4): the maintainer confirms the split when signing.
- Answer quality with memory is "Not verified" in the PR, as the ticket says.
