# RAG-3.4 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr · 2026-12-10

Pattern followed: `api/app/core/events/consumer.py` + `api/tests/utils/events.py` (a protocol, a real implementation with
`close`, a fake for unit tests) and `api/app/services/chat/retrieval.py` (a class that owns short sessions, checks the
vector length, maps "dependency down" and logs the error class only). The handler to extend is
`DocumentConsumerService._handle` (`api/app/services/embedding/document_consumer.py`), as ADR-118 foresaw.
Branch (made at `/implement`): `feat/RAG-3.4-embed-store`.

## Contract changes
- boundary: `document.added` unchanged. The summary line of `--consume-documents` becomes
  `consumed N events, M chunks, A already stored, K skipped` (only people read it). No HTTP change, no `openapi.json`.
- data: first writer of `documents` and `chunks`, in the shape ADR-112 and ADR-118 fixed; no migration. The dev database
  holds 4 soft-deleted `scratch/rag-4.2/*` documents from RAG-4.2: they are left alone and not counted.
- settings added: `EMBEDDING_BATCH_SIZE` (default 32, `>= 1`).
- infra: no new service or dependency. `ingest` now needs `DATABASE_URL` and `OLLAMA_EMB`, which
  `api/.env.development` already provides to it.

## Requirements (ordered, each independently verifiable)

### R1 — The document store (S)
- files: `api/app/services/embedding/document_store.py` (new): protocol `DocumentStore` (`stored_hash`, `save`, `close`),
  `StoreUnavailableError`, and `SqlDocumentStore(engine)`.
  `StoreUnavailableError` and the Ollama error build their text from the error class and setting name only.
  `api/tests/integration/db/test_db_document_store_service.py` (new).
- layer: embedding service.
- behaviour: `stored_hash(source_path) -> str | None`; `save(source_path, content_hash, drafts, embeddings)` adds the
  `Document` and its `Chunk`s and commits once. `OperationalError`, `InterfaceError`, `OSError`, `TimeoutError` become
  `StoreUnavailableError`; anything else propagates. The store commits itself: there is no route (convention 2 exception,
  as `RetrievalService`; ADR-120). `stored_hash` does **not** filter `deleted` (exception to convention 4, with a `WHY:`
  comment): the unique index on `source_path` covers soft-deleted rows (ADR-112), so filtering would make the insert fail
  on every restart.
- test (real Postgres, `unseeded_session_factory` / `unseeded_database_url`): rows and their fields (AC1); title from
  headings and NULL without; zero drafts; a failing chunk insert leaves no document (AC2); soft-deleted path is
  reported as stored; unreachable database raises `StoreUnavailableError`.
- executed how: the integration tests, then R2's real run.

### R2 — Embed and store in the consumer and the command (M)
- files: `api/app/services/embedding/document_consumer.py` (change), `api/app/cli/consume_documents.py` and
  `api/app/cli/__init__.py` (change), `api/app/config.py` (change), `api/.env.example` and
  `api/.env.development.example` (change), `api/tests/utils/documents.py` (new: `FakeDocumentStore`, `FakeEmbeddings`),
  `api/tests/unit/test_document_consumer.py`, `test_cli_consume.py`, `test_config.py` (change),
  `api/tests/conftest.py` (the new variable joins those cleared between tests), and the comments that go stale: the
  `document_consumer.py` docstring and `Document.content_hash` in `api/app/models/embedding/document.py`.
- behaviour: parse the event → `stored_hash` (stored: log, count `already stored`, commit) → read, check hash, chunk →
  `aembed_documents` in batches of `EMBEDDING_BATCH_SIZE`, with no session open → check count and length → `save` →
  commit the offset. `DEPENDENCY_ERRORS` from the embedding call become one "Ollama is unreachable" error; it and
  `StoreUnavailableError` end the command with one stderr line and exit 1, offset uncommitted. `restart: on-failure`
  is the retry (as for a dead broker). The command calls `forbid_cloud_tracing(os.environ)` before building the
  embeddings, refuses a missing `DATABASE_URL` in one line, and closes the store (disposes the engine) on every exit.
  `main` gets injectable store and embeddings factories next to `consumer_factory`.
- existing assertions change on purpose, with the behaviour: the summary line and the log line `chunked <path>: chunks=n`
  becomes `stored <path>: chunks=n`. No test is removed or narrowed (B3).
- test: AC1 order (embed, save, then commit); AC3 both hashes (no embed call); AC4 for each dependency (no commit); wrong
  length raises; batches of the configured size; per dependency, stderr is exactly one line and holds neither the
  `DATABASE_URL` nor the `OLLAMA_EMB` value; a stop finishes the file in hand; no text or vector in logs (AC5);
  tracing variable refused.
- executed how: R3.

### R3 — Real run and docs (S)
- files: `docker-compose.yml` (comments of `ingest` only; an ask-first path, so the edit is confirmed at its prompt),
  `docs/` (list below).
- executed how, on the compose stack with Ollama on the host:
  1. `docker compose up -d --build`, `uv --directory api run python -m app.cli --publish-corpus` (the group's offsets
     are past the old events, so a publish is needed).
  2. SQL: 193 live corpus documents, 0 of them without a live chunk, chunk count (3.3 measured 6489), vector dimension.
  3. Publish again: counts unchanged, log says already stored (AC6).
  4. `docker compose stop ollama` is not possible (host process), so AC4 is run for Postgres (`docker compose stop db`
     with an event pending) and for Ollama by a one-off container with `OLLAMA_EMB` on a closed port.
  5. One `POST /api/v1/chat/stream` with a signed-in dev account, saving the request and the answer: the first answer
     from the real docs (needs qwen3:8b loaded).
  6. Record duration, `pg_total_relation_size('chunks')` (ADR-112 follow-up), `docker stats` and `ollama ps`.

## Added after approval (maintainer, 2026-12-10)
A file that Ollama or Postgres refuses every time is skipped instead of retried for ever (ADR-120).

## Docs to update in this PR
- [x] `docs/features/RAG-3.4/spec.md` (criteria checked off)
- [x] `docs/ARCHITECTURE.md`: data truth, boundaries (consumer to Postgres and Ollama), ingestion flow, planned list
- [x] `docs/DOMAIN_GLOSSARY.md`: Ingestion consumer, Document-added event, Chunk (no longer "only logs")
- [x] `docs/RUNBOOK.md`: run ingestion, check counts, what a changed `CHUNK_*` needs until 3.5 (clearing the corpus
      tables by hand is destructive and is described, not scripted)
- [x] `docs/decisions/ADR-120-embed-and-store-chunks.md`: content-only embedding, one transaction per file, skip if
      stored, store-owned commit, restart as retry
- [ ] Scope breakdown doc status for 3.4: left to the maintainer

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| Content-only embedding loses ancestor headings in split pieces | weaker baseline recall; changing it re-embeds everything | accepted for the baseline; 6.9 measures it against run 0 |
| Skip-if-stored keeps old chunks after a file or `CHUNK_*` change | eval run on stale chunks (P2) | warning on a changed hash; RUNBOOK; 3.5 fixes the file case, not `CHUNK_*` |
| The largest file (343 chunks, about 20 s) is near the 30 s stop grace | a stop may kill it; it is read again, nothing half-stored | time it in R3 |
| Memory (P4): bge-m3 about 0.7 GB in Ollama, plus qwen3 during step 5 | swapping on 16 GB | `ollama ps` and `docker stats` in R3 |
| `ingest` can start before the API has migrated a new database | it crashes and restarts until the tables exist | accepted; noted in RUNBOOK |

## Assumptions
- Measured here on 2026-12-10: bge-m3 embeds 128 chunk-sized inputs in 7.4 s, so the corpus takes roughly 6 minutes.
  The Kafka client keeps its heartbeat while embedding is awaited, and 20 s is far under its 300 s poll limit.
- One consumer and one partition (ADR-115), so check-then-insert needs no lock; the unique index is the backstop.
- Ollama's default truncation never applies: chunks are at most 1000 characters, the model reads 8192 tokens.
