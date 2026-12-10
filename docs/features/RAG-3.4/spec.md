# RAG-3.4 — Consumer: embed with bge-m3 and store chunks with metadata

## Problem
The `ingest` consumer (RAG-3.3, ADR-118) cuts each corpus file into chunks and only logs the count. The tables
`documents` and `chunks` (ADR-112) hold nothing from the corpus, so the chat stream (RAG-4.2) cannot answer from the
docs. The scope breakdown's done criterion for 3.4: "Every file has chunks in the database".

## Goal / business value
Ranked goal 1 (learn RAG: the embed-and-store half of ingestion) and goal 2 (the stored vectors are what the baseline
is measured on).

## Scope
- in: embedding each chunk with bge-m3 through Ollama; writing one `documents` row and its `chunks` rows per file in
  one transaction; skipping a file that is already stored; a setting `EMBEDDING_BATCH_SIZE`; the CLI wiring (database,
  embeddings, tracing guard); ADR-120; docs.
- **out (explicit):** replacing the chunks of a changed file, and any other re-ingestion by hash (3.5); a
  "document ready" event (the maintainer's one-worker idea in ADR-118: no reader exists yet); the search endpoint
  (3.6); contextual embeddings such as prefixing the heading path (6.9); retries inside the process or a dead-letter
  topic; any HTTP route, migration or `api/openapi.json` change; admin upload (7.1).

## Acceptance criteria
- [x] AC1 Given an event for a file that is not stored, when it is handled, then one `documents` row (`source_path`,
      `content_hash` from the event, `title` = the first heading of the first chunk that has one, else NULL) and one
      `chunks` row per chunk exist, with `chunk_index` 0..n-1, `content` as chunked, `metadata` =
      `{"headings": [...]}`, `parent_id` NULL and a 1024-value `embedding` of the chunk's `content`.
- [x] AC2 The rows of one file are committed together or not at all, and the Kafka offset is committed only after them.
- [x] AC3 Given a `source_path` that is already stored (soft-deleted included), then nothing is embedded or written, the
      event is committed, and the log says so. If the stored hash differs from the event's, the log is a warning that
      names 3.5.
- [x] AC4 If Ollama or Postgres cannot be reached, the command writes one stderr line (no URL, no password), exits 1 and
      does not commit the event; after a restart it is handled.
- [x] AC5 No chunk text and no vector appears in a log or an error line (D8). With a cloud tracing variable on, the
      command refuses to start (P1).
- [x] AC6 A recorded run on the compose stack leaves every one of the 193 corpus files with at least one chunk, and a
      second publish adds no rows. Chunk count, duration, `pg_total_relation_size('chunks')` and memory are recorded.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| A file with no chunks (empty, or headings only) | the document row is stored with no chunks, logged `chunks=0` | plan R2 |
| The same file twice (the topic holds repeats) | second one skipped (AC3) | maintainer, 2026-12-10 |
| A changed file (new hash) | skipped with a warning; stays old until 3.5 | maintainer, 2026-12-10 |
| Ollama has no `bge-m3` | AC4 (exit 1, restart, read again) | plan R2 |
| Ollama or Postgres refuses one file's data every time | the file is skipped, logged and committed; the next one is handled (ADR-120) | maintainer, 2026-12-10 |
| Embedding of the wrong length or count | `RuntimeError`, a configuration bug, as in `RetrievalService` | plan R2 |
| Invalid event, unreadable file, hash differs from the file | unchanged from 3.3: logged, counted, committed | ADR-118 |
| SIGTERM during a file | the file is finished; if Docker kills it after 30 s, nothing was committed and it is read again | plan R2 |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | What to do with an already stored file | skip, whatever the hash (answered 2026-12-10) | No |
| 2 | What text is embedded | the chunk's `content` only. It holds its own heading line in the first piece of a section; ancestor headings are not added. Changing it later means re-embedding, and a new eval run (P2) | Yes, at approval |
| 3 | Emit a "document ready" event | no | Yes, at approval |
| 4 | Batch size | 32 chunks per Ollama call | No |
| 5 | Who commits (convention 2: routes commit) | the document store does: there is no route here, as `RetrievalService` | Yes, at approval |
| 6 | Does the "already stored" lookup filter `deleted` (convention 4) | no: the unique index on `source_path` covers soft-deleted rows | Yes, at approval |
