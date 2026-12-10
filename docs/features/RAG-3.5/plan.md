# RAG-3.5 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr · 2026-12-10 

Pattern followed: `api/app/services/embedding/document_store.py` (`SqlDocumentStore`: a short session and one transaction
per call, error mapping by class, no data in messages) with `api/tests/integration/db/test_db_document_store_service.py`
and `FakeDocumentStore` (`api/tests/utils/documents.py`). The handler to extend is `DocumentConsumerService._handle`.
Branch (made at `/implement`): `feat/RAG-3.5-reingest`.

## Contract changes
- boundary: `document.added`, the CLI summary line and HTTP are unchanged; no `openapi.json` change. The per-file log
  gains `replaced <path>: chunks=n`; the "another content hash" warning goes away.
- internal: `DocumentStore.stored_hash(path) -> str | None` becomes `find(path) -> StoredFile | None`
  (`content_hash`, `deleted`); `save` now creates **or** replaces. Only the consumer and the fake use it.
- data: no migration. A replaced file keeps its `documents.id`; its old chunk rows stay with `deleted = true`. Rollback
  is the code revert: the old code reads the same rows.

## Requirements (ordered, each independently verifiable)

### R1 — `save` replaces a live document (M)
- files: `api/app/services/embedding/document_store.py`,
  `api/tests/integration/db/test_db_document_store_service.py`.
- layer: embedding service.
- behaviour: in one transaction, select the **live** document of `source_path`. None: insert, as today. Found: set the
  live chunks of that document to `deleted`, update `content_hash` and `title`, add the new chunks. A soft-deleted
  document is not selected, so the insert hits the unique index and raises (the consumer never asks for that). The
  existing error mapping (`StoreUnavailableError`, `DocumentRejectedError`) covers a normal insert and a replacement.
  The insert over a soft-deleted document raises `IntegrityError` (class 23), deliberately not mapped: it is a bug, and
  ADR-121 says so. A store test asserts it.
- test (real Postgres): replacement keeps the document id, moves hash, title and `updated_at`, soft-deletes old chunks
  and adds live ones (AC2); zero new chunks; a failing chunk insert leaves the old chunks live and the old hash (AC3);
  a NaN vector raises `DocumentRejectedError` and changes nothing; another document's chunks are untouched; a chunk cited
  in `chat_message_sources` is replaced and the citation stays; `RetrievalService.search` returns only new chunks (AC4).
- executed how: the integration tests, then R3's real run.
- risk: the FK `RESTRICT` rules are not triggered, since no row is removed.

### R2 — The consumer replaces on a changed hash (S)
- files: `api/app/services/embedding/document_store.py` (`find`, `StoredFile`),
  `api/app/services/embedding/document_consumer.py`, `api/tests/utils/documents.py`,
  `api/tests/unit/test_document_consumer.py`, the store tests (`stored_hash` cases move to `find`), and the stale comments
  (`document_consumer.py` docstring, `Document.content_hash` in `api/app/models/embedding/document.py`).
- layer: embedding service.
- behaviour: `find` does not filter `deleted` (the existing `WHY:` stays). Soft-deleted: log, count `already stored`,
  commit. Same hash: as today. Other hash: the normal read, chunk, embed, `save` path, which logs `replaced`; `_load`
  already refuses a file that does not match the event (AC5).
- existing assertions change on purpose with the behaviour: the "already stored with another content hash" case now
  expects a replacement. No test is removed or narrowed (B3).
- test: AC1 (no embed call); AC2 (embed, save, commit, log); AC3 (embedding failure and a refused file keep the old
  version in the fake); AC5 (stale event: skipped, nothing saved); AC6.
- executed how: R3.

### R3 — Real run and docs (S)
- files: the docs listed below.
- executed how, on the compose stack with Ollama on the host:
  1. `docker compose up -d --build`; count live and deleted documents and chunks; publish the corpus twice and let
     `ingest` finish each time; counts unchanged, no duplicate live `(document_id, chunk_index)` (AC7).
  2. A change is shown without editing the corpus (ADR-114) or the dev data: a new database `rag35_scratch` on the same
     Postgres (`docker compose exec db sh -c 'createdb -U "$POSTGRES_USER" rag35_scratch'`, then
     `DATABASE_URL=<scratch url> uv --directory api run alembic upgrade head`), a copy of two corpus files in the session scratch folder, and its own
     topic and group (`KAFKA_DOCUMENT_ADDED_TOPIC`, `KAFKA_INGEST_GROUP_ID`). Run `--publish-corpus` and
     `--consume-documents` from the host with `DATABASE_URL` and `CORPUS_DIR` overridden: ingest, ingest again, edit one
     copy, ingest, then SQL on hashes and live and deleted chunks, and one `RetrievalService.search` showing the new text.
     Then, with the consumer stopped, reset the scratch group to the earliest offset (`kafka-consumer-groups.sh
     --reset-offsets --to-earliest`, as in the RUNBOOK) and consume again: the old events of the edited file are skipped
     as `its content hash differs from the event` and SQL shows nothing changed (AC5).
  3. The scratch database and topic are left in place (rule C4); the report gives `dropdb` and
     `kafka-topics.sh --delete` commands for them.

## Docs to update in this PR
- [ ] `docs/features/RAG-3.5/spec.md` (criteria checked off)
- [ ] `docs/decisions/ADR-121-replace-chunks-of-a-changed-file.md`: soft-delete replacement, hash-only trigger; supersedes
      "a stored file is left alone" of ADR-120
- [ ] `docs/decisions/ADR-120-embed-and-store-chunks.md`: a pointer to ADR-121
- [ ] `docs/ARCHITECTURE.md`: ingestion flow; "replacing changed files" leaves the planned list
- [ ] `docs/RUNBOOK.md`: publishing again now refreshes changed files; the truncate is only for settings changes
- [ ] `docs/DOMAIN_GLOSSARY.md`: Chunk (a replaced chunk is soft-deleted)
- [ ] Scope breakdown doc status for 3.5: left to the maintainer

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| Soft-deleted vectors stay in the HNSW index, and old versions are near copies of the new ones, so after many versions a search could return fewer than `RETRIEVAL_TOP_K` live chunks | weaker retrieval, eval runs differ (P2) | R1's search test; recorded in ADR-121; a database with replaced files is rebuilt before an eval baseline |
| Stale events in the topic are read again | an old version comes back | AC5 test: `_load` compares the file's hash with the event's |
| Replacing a large file (343 chunks, 26 s) nears the 30 s stop grace | a kill rolls back; the event is read again | one transaction (AC3 test) |
| Memory (P4) | none added: no new service or model; soft-deleted rows add about 14 KB of table and index per chunk (92 MB / 6489) | the figure from ADR-120 |

## Assumptions
- Signing this plan also approves spec question 3: an event never revives or changes a soft-deleted document.
- One consumer and one partition (ADR-115), so find-then-save needs no lock; the unique index backstops an insert.
- `parent_id` is null in every row (set from 6.8 on), so replacement does not walk chunk trees.
- The compose stack and Ollama with `bge-m3` run on this machine, as in RAG-3.4.
