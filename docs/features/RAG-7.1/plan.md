# RAG-7.1 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr · 2026-12-29

Pattern followed: the turn event of 6.13 for the producer side (`api/app/services/chat/turn_publisher.py`, `app/main.py` lifespan, `get_turn_publisher`), `CorpusPublisherService` for the event (`app/services/embedding/corpus_publisher.py`), `routers/files.py` for an admin-guarded multipart route and `FilesService` for storing bytes in the `File` row, `DocumentConsumerService._load` for reading and hash-checking a file (ADR-118, ADR-121). Branch `feat/RAG-7.1-admin-upload` from `main` (A1). One PR, draft.

## Contract changes
- boundary: `POST /api/v1/documents` (additive, admin only, multipart `file`, 202); the `document.added` event gets an optional `file_id` (additive, ADR-115 said so; left out of the JSON when `None`, so corpus events keep their bytes); no change to `/files`. **`ingest` must be rebuilt before the first upload**: an old image refuses an event with `file_id` (`extra="forbid"`) and skips and commits it.
- data: no migration. An upload is one `File` row (`name` = `uploads/<name>.md`, `mimeType` `text/markdown`, `createdById` the first uploader), updated in place on a re-upload (bytes, size, hash; `createdById` stays) so an old event fails its hash. New chunks and documents are written by the existing `DocumentStore`. Rollback: soft-delete the `File` and `documents` rows; nothing else reads them. Consequence, in the RUNBOOK: a soft-deleted document is never revived (ADR-121), so that name is never ingested again, and the upload returns 202 anyway.
- settings: `DOCUMENT_UPLOAD_MAX_SIZE` (new; `.env.example` files follow).
- generated output: `api/openapi.json` via `uv --directory api run python -m app.cli --export-openapi`.

## Requirements (ordered, each independently verifiable)

### R1 — The event carries an optional `file_id` (S)
- files: `api/app/schemas/embedding/document_events.py` (change: `file_id: str | None = None`, a UUID pattern, a validator: a path under `uploads/` needs `file_id`, a `file_id` needs the `uploads/` prefix; a model serializer drops `file_id` when `None`, because `KafkaEventPublisher.publish` uses `model_dump_json()`), `api/tests/unit/test_document_events.py` (change; the existing exact-JSON assertion stays unchanged).
- layer: schema (contract with the consumer and the route).
- test: an event without `file_id` still validates and serialises byte for byte as before; both halves of the validator refuse; `extra="forbid"` still holds.
- executed how: the unit run; `test_corpus_publisher.py` unchanged and green.
- risk: none.

### R2 — `ingest` reads an upload's bytes from Postgres (M)
- files: `api/app/services/embedding/upload_reader.py` (new: `UploadReader` protocol and `SqlUploadReader` over the engine's session factory, one short session per read, database-down errors mapped to `StoreUnavailableError` as `SqlDocumentStore` does, selects `File.content` where `id`, `name == source_path`, mime `text/markdown`, not deleted), `api/app/services/embedding/document_consumer.py` (change: `_load` splits into reading bytes, which is the corpus folder or the reader, and the shared hash, UTF-8, NUL and chunk steps; no row, or another hash, is a `_SkipError`), `api/app/cli/consume_documents.py` (change: build the reader on the same engine), and the other callers: `api/tests/utils/eval/ingestion.py`, `api/tests/integration/db/test_db_document_store_service.py`, `api/tests/unit/test_cli_consume.py`. The reader is an optional keyword; an upload event with no reader is skipped and logged.
- layer: service, cli.
- test: `tests/unit/test_document_consumer.py` (change: a fake reader; stored on a matching hash; skipped on a missing row, a hash that differs, a non-UTF-8 body; a corpus event never calls the reader), `tests/integration/db/test_db_upload_reader.py` (new: real Postgres; a deleted row, a row of another name and a png row are not read), and a unit test that a database-down error ends the run with the event uncommitted.
- executed how: with the stack up (`docker compose up -d --build`), a scratch script in the scratchpad inserts a `File` row and publishes the event with `KafkaEventPublisher`; `docker compose logs ingest` shows `stored uploads/<name>`, and `documents` holds it.
- risk: the reader and the store share one engine; check the pool size is enough (the consumer handles one event at a time).

### R3 — `DocumentUploadService` and the setting (M)
- files: `api/app/services/embedding/document_upload.py` (new: `store(account_id, filename, content) -> UploadedDocument` validates name, size, UTF-8, NUL, takes `pg_advisory_xact_lock(hashtext(source_path))`, then finds the row by `name == source_path`, mime `text/markdown` and `deleted = false` (the reader's filter; a client's PNG of the same name is never matched) and inserts or updates it, keeping `createdById` of the first uploader, and flushes; `announce` is `DocumentPublisher`'s, below),
  `api/app/services/embedding/document_publisher.py` (new, app-scoped like `TurnPublisher`: holds the topic-ready flag, publishes `DocumentAdded` keyed by `source_path`, and unlike `TurnPublisher` raises `ServiceUnavailableError` on `EventBusError` so the route answers 503), `api/app/schemas/embedding/documents.py` (new: `DocumentUploadResponse`, camelCase like `FileMetadataResponse`), `api/app/config.py` (`document_upload_max_size`, default 1 MiB, above the largest corpus file; checked first), `api/.env.example`, `api/.env.development.example`.
- layer: service, schema. Services flush; the route commits (convention 2). No new error code: `ValidationFailedError`, `PayloadTooLargeError`, `ServiceUnavailableError` exist.
- test: `tests/unit/test_document_upload.py` (every AC6 case; the path and hash; `announce` publishes once per call with `FakeEventPublisher` and maps a bus error to 503; no filename text in an error, D8), `tests/integration/db/test_db_document_upload.py` (insert, update in place on the same name, two names, the lock does not block other names, bytes round-trip, a client's PNG row of the same name stays untouched, a second admin re-uploads and the owner stays the first).
- executed how: the integration run; a scratch call of `store` and `announce` on the real stack feeds R2's check.
- risk: `File.name` may be too short or refuse `/` by `FileName`; the service writes the column directly (`FileName` guards the form field only), so it is checked in the test.

### R4 — The route, the wiring and OpenAPI (M)
- files: `api/app/routers/documents.py` (new: `POST /documents`, `Depends(require_roles(AccountRoleType.ADMIN))`, `UploadFile`, `await session.commit()` then `announce`), `api/app/main.py` (the router in `ROUTERS` and the tag `documents` in `TAGS`, as `test_routers_layout.py` requires; `app.state.document_publisher = DocumentPublisher(KafkaEventPublisher(settings), topic)`, closed in the lifespan, builds no connection at boot), `api/app/dependencies.py` (`get_document_upload_service`, `get_document_publisher`), `api/openapi.json` (regenerated).
- layer: router, dependency.
- test: `tests/integration/http/test_http_documents.py` (new; overrides `get_document_publisher` through `app.dependency_overrides` with a `DocumentPublisher` over a `FakeEventPublisher` the test holds, since the autouse `offline_turn_events` fixture only fakes the Kafka class; every refusal asserts zero `File` rows and zero published events; no file part 422, 401, a client 403, an admin 202 and one event, a bad name 422, an oversize 413, a bus error 503 with the bytes stored, a second upload of a name keeps one row), `tests/unit/test_openapi_stale.py` stays green.
- executed how: `curl` against the stack with the seeded admin and client tokens (AC1, AC3, AC6); the stale OpenAPI test.
- risk: the body-limit middleware (12 MiB) is above the new limit, so the route's own 413 answers first; the test sends a file one byte over.

### R5 — Docs and ADR-152 (S)
- files: `docs/decisions/ADR-152-admin-upload.md` (new: bytes in Postgres, one row per name, route commits then publishes, uploaded text is public to signed-in accounts, the 503 landmine with the three off techniques, `uploads` becomes a self-query section), `docs/ARCHITECTURE.md` (the layout row, one boundary row for the upload, flows 4 and 6; the "revisit with admin uploads" sentence answered; "Planned, not built yet" and "The text itself comes from the corpus folder" corrected), `docs/DOMAIN_GLOSSARY.md` (Upload, Upload source path; the rows Admin, File, Document and Document-added event), `docs/RUNBOOK.md` (how to upload and where it fails), `docs/EVALUATION.md` (one line: the eval ingests the corpus folder only, so uploads change no score; 7.3 measures).
- layer: docs. Same PR (E1).
- test: none; the docs are read against the code.
- executed how: grep the new names in the docs.
- risk: none.

### R6 — Run it end to end and record it (S)
- files: `docs/features/RAG-7.1/verification.md` (new).
- test: none new.
- executed how: `docker compose up -d --build` with Ollama running; as client then admin `curl -F file=@note.md` to `/api/v1/documents`; `docker compose logs ingest`; `psql` on `documents` and `chunks`; `POST /api/v1/search` for a phrase only the upload holds; re-upload changed bytes (soft-deleted and live chunk counts); stop Kafka and upload for the 503, start it and upload again. Outputs pasted (B2, B5).
- risk: Ollama or Docker not available here: then listed under "Not verified", never claimed.

## Docs to update in this PR
- [x] docs/features/RAG-7.1/spec.md (acceptance criteria checked off), verification.md
- [x] docs/ARCHITECTURE.md, docs/DOMAIN_GLOSSARY.md, docs/RUNBOOK.md, docs/EVALUATION.md (one line)
- [x] docs/decisions/ADR-152 (a new pattern: bytes of an ingested document come from Postgres)

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| An old event replayed over a newer upload | old text live again | R3 updates the row in place; R2's test replays an old hash and expects a skip |
| Uploads break search while child, context or graph techniques are on, and `--build-contextual-chunks` stops at the first upload (`ContextualBuilder._read` reads every live document from the corpus folder) | 503 on `/search`; a build command that cannot clear it | stated in ADR-152 and the RUNBOOK; the flags are off and dropped; a follow-up ticket is proposed in the PR body; not fixed here (C1) |
| Uploaded text reaches every account and the local model's prompt | data exposure, prompt injection by an admin | open question 1: the maintainer records the answer in the spec with name and date before ADR-152 is written (R5 waits for it); the admin is trusted; the answering prompt is unchanged |
| Event sent but the commit rolled back, or the reverse | an orphan event or an unannounced row | commit first, publish second; an orphan fails its hash lookup and is skipped; a missing event is fixed by sending the upload again (AC7) |

## Assumptions
- The scope row is the whole ticket: "upload endpoint, admin only, publishes a `document.added` event; the client role is refused, an admin upload is ingested".
- Choices of 2026-12-16 hold: bytes in `File`, `uploads/<name>.md`, an optional `file_id`, replace by ADR-121. Re-checked against the code above: the `File` table, the event contract and `DocumentStore` are unchanged by Phase 6.
- 202 Accepted, because ingestion is asynchronous; the response says nothing about chunks.
- Size is R1 S, R2 M, R3 M, R4 M, R5 S, R6 S: about one day, so one PR (F2 checked).
