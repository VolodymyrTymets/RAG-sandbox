# ADR-152 — Admin upload: the bytes stay in Postgres, one row per name, the event gets an optional `file_id`

- **Date:** 2026-12-29
- **Status:** accepted
- **Deciders:** maintainer
- **Ticket:** RAG-7.1

## Context
The corpus is the pinned NestJS docs in a folder that `fetch-corpus.sh` replaces and the eval checks by digest, so an admin's file cannot live there. ADR-115 sent no content in the event and said the upload would extend the contract; ADR-118 and ADR-121 give the consumer and the replace rule. On 2026-12-16 the maintainer chose to keep the bytes in the Postgres `File` table and to name uploads `uploads/<name>.md`.

## Decision
- **Route.** `POST /api/v1/documents`, multipart `file`, `require_roles(ADMIN)` and `live_account` (a client is 403, no token or a deleted account 401: `require_roles` alone does not look at the account's `deleted` flag, and this route writes to the docs every account searches), answers 202 with `sourcePath`, `contentHash` and `size`. The name must match `[A-Za-z0-9][A-Za-z0-9._-]{0,99}\.md`; the body must be UTF-8 text with something other than white space and no NUL byte (a file of headings only passes and has no chunk) and at most `DOCUMENT_UPLOAD_MAX_SIZE` (1 MiB; the largest corpus file is 249,820 bytes). The declared type is not trusted. No new error code.
- **Storage.** One `File` row per `uploads/<name>.md`, found by name, mime type `text/markdown` and not deleted (a client can own an image of any name through `/files`, so the type is part of the key). A re-upload updates the row in place and keeps its first owner; a transaction advisory lock on the path serialises two uploads of one name, because `File.name` has no unique index. No migration.
- **Event.** `DocumentAdded` gets an optional `file_id`, left out of the JSON when empty so corpus events keep their bytes. A path under `uploads/` needs a `file_id` and only such a path may carry one. `ingest` rebuilt before the first upload: an older image refuses the new field (`extra="forbid"`) and skips the event.
- **Order.** The route commits the row, then sends the event. A bus that is down is a 503 after the commit; sending the same upload again repeats the event and the consumer skips an unchanged file (ADR-121).
- **Consumer.** An event with a `file_id` is read through `DocumentStore.read_upload` (same engine, same error mapping) instead of the corpus folder; the hash, UTF-8 and NUL checks are shared. Because the row is updated in place, the bytes always match the newest event and an old event of a replaced upload fails its hash and is skipped, as ADR-121 requires.
- **Visibility.** Uploaded text is searchable and answerable by every signed-in account, as the corpus is (maintainer, 2026-12-29). The admin is trusted; the answering prompt is unchanged.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| A new table for uploads | the `File` table already holds bytes with an owner and soft delete; no migration needed |
| One `File` row per upload version | an old event would match an old row and bring old text back (ADR-121) |
| Write the file into the corpus folder | `fetch-corpus.sh` replaces it, the eval checks its digest, and the corpus folder is not in the API image (ADR-114), only mounted read-only into `ingest` (ADR-118) |
| Put the text in the event | big messages (ADR-115) |
| Send the event before the commit | the consumer could look for a row that is not there yet |
| Allow `.md` on `/files` | that route is for images and owner-only reads; it would also let a client add a document |

## Consequences
- Positive: the whole ingestion flow now runs from a route to Postgres, which 7.4 tests.
- Accepted cost: `uploads` becomes a docs section for self-query (off by default).
- Accepted cost: an upload has no child chunks, contexts or graph entities. A live chunk without one is a 503 with `RETRIEVAL_SMALL_TO_BIG` or `RETRIEVAL_CONTEXTUAL` on (both off, dropped), and `--build-contextual-chunks` stops at the first upload because it reads every live document from the corpus folder. Not fixed here (C1); a follow-up ticket is proposed in the PR.
- Accepted cost: soft-deleting an upload by hand is final for that name (ADR-121), and the route still answers 202.
- Accepted cost: no route lists, reads or deletes uploads; 7.2 adds the page.

## Revisit when
Uploads need to be private to an account, the child, context or graph techniques come back, or uploaded files must be deleted or listed.
