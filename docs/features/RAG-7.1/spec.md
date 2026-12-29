# RAG-7.1 — Admin upload endpoint that publishes a `document.added` event

## Problem
The corpus is only the pinned NestJS docs, fetched into `api/assets/corpus/` and sent by `--publish-corpus` on the host. An admin cannot add a document: there is no route, and the corpus folder cannot hold uploads (`fetch-corpus.sh` replaces it and the eval checks its digest). Phase 6 is done, so search works (memory note, scope breakdown order).

## Goal / business value
Goal 1 (learn and practise RAG): the full ingestion flow, route to Kafka to `ingest` to Postgres, exists end to end, which 7.4 needs. Goal 2 is protected: the eval ingests the corpus folder into its own database, so uploads cannot move a score (P2); 7.3 re-runs it.

## Scope
- in: `POST /api/v1/documents`, admin only, one Markdown file per call; the bytes stored in Postgres (the `File` table, as chosen on 2026-12-16); a `document.added` event with an optional `file_id`; the `ingest` consumer reads an upload's bytes from Postgres; the source path is `uploads/<name>.md` and a re-upload of a name replaces its chunks (ADR-121); docs, ADR-152, OpenAPI.
- **out (explicit):** the upload page (7.2); re-running the eval (7.3); the real-broker end-to-end test (7.4); listing, downloading or deleting uploads; building child chunks, chunk contexts or graph entities for an upload (a live chunk without one is a 503 only while `RETRIEVAL_SMALL_TO_BIG` or `RETRIEVAL_CONTEXTUAL` is on, both off and dropped; graph search is not affected); non-Markdown formats, several files per call, S3 (8.9); per-document visibility (uploaded text is searchable by every signed-in account, as the corpus is); any change to `/files` or its image-only allowlist.

## Acceptance criteria
- [x] AC1 Given a signed-in client, when it posts a `.md` file to `/api/v1/documents`, then 403 and nothing is stored or sent.
- [x] AC2 Given no token, then 401.
- [x] AC3 Given an admin and a valid `.md` file, when it posts, then 202 with `sourcePath` `uploads/<name>`, `contentHash` and `size`; the bytes are in the `File` table; one `document.added` event with that path, the sha256 and the `file_id` is on the topic.
- [x] AC4 Given the stack is up, when an admin uploads a file, then within a minute `documents` holds `uploads/<name>` with live chunks and `POST /search` returns one of them for a phrase only the upload holds.
- [x] AC5 Given the same name is uploaded again with other bytes, then the old chunks are soft-deleted and the new ones live (ADR-121); an old event replayed later does not bring the old text back.
- [x] AC6 Given a bad upload (no `.md` name, a path in the name, not UTF-8, a NUL byte, empty, over the limit, no file part), then 422 (413 over the limit) with the standard error body and nothing stored or sent.
- [x] AC7 Given Kafka is down, when an admin uploads, then 503 with the standard body, the bytes are stored, and the same upload sent again after Kafka returns is ingested.
- [x] AC8 `--publish-corpus` and the existing consumer tests behave as before (an event without `file_id` is unchanged); `api/openapi.json` is regenerated; lint, mypy, format and the unit tests pass.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| Same name, same bytes | 202; the event is sent; the consumer logs "already stored" | ADR-121 |
| Two uploads of one name at once | an advisory lock on the path serialises the row update; the later hash wins, the earlier event is skipped on its hash | plan R3 |
| Event consumed before the row is visible | not possible: the route commits first, then publishes | plan R4 |
| Row missing or its hash differs when consumed | skipped, logged by path, committed (as a changed corpus file, ADR-118) | ADR-118 |
| Name with `/`, `..`, spaces, a long name, upper-case `.MD` | 422; names match `[A-Za-z0-9][A-Za-z0-9._-]{0,99}\.md` | assumption |
| A client sends a `document.added` for `uploads/` by hand | the schema refuses a path under `uploads/` with no `file_id` and the reverse | plan R1 |
| Browser sends `application/octet-stream` for `.md` | accepted: the type is not trusted, the name and the UTF-8 decode are checked | assumption |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Uploaded text is returned by `/search` and the chat to every signed-in account, clients included (ARCHITECTURE, flow 6, "revisit with admin uploads"). Is that intended? | Yes: one shared knowledge base, admin-curated; per-document visibility is a later ticket | **Yes** (F2, auth and data exposure): **answered yes by Volodymyr, 2026-12-29**: one shared knowledge base, visible to all signed-in accounts |
| 2 | Upload limit | a new `DOCUMENT_UPLOAD_MAX_SIZE`, default 1 MiB (R3 checks the largest corpus file first) | No |
| 3 | Bytes in the `File` table, one row per name updated in place (an old event then fails its hash) | Yes, as chosen on 2026-12-16; no migration | No |
| 4 | `ingest` also starts with no corpus folder? Today `consume_documents` checks for Markdown there | Left as is; R2 states the check and does not widen it | No |
