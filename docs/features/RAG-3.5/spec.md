# RAG-3.5 — Re-ingest safely: replace the chunks of a changed file

## Problem
Since RAG-3.4 the `ingest` consumer leaves every stored file alone (ADR-120). An unchanged file is right to skip, but a
file whose content changed is skipped too: it keeps its old chunks, with a warning that names this task. The only way to
refresh it today is to truncate the corpus tables by hand. The scope breakdown's done criterion: "Running ingestion twice
creates no duplicates" (already true; it must stay true).

## Goal / business value
Ranked goal 1 (learn RAG: keeping an index up to date) and goal 2 (the stored vectors must match the corpus a run
measures).

## Scope
- in: a live document whose event carries another `content_hash` gets its chunks replaced in one transaction (old ones
  soft-deleted, new ones inserted, `content_hash`, `title` and `updated_at` updated); an unchanged file stays skipped
  without an embedding call; ADR-121; docs.
- **out (explicit):** hard-deleting old chunks (maintainer, 2026-12-10); re-ingesting after a change of `CHUNK_SIZE`,
  `CHUNK_OVERLAP` or the embedding model (maintainer, 2026-12-10: still a manual truncate); removing documents whose file
  left the corpus (no event is sent for them); reviving a soft-deleted document; cleaning up soft-deleted vectors or
  tuning HNSW (`hnsw.iterative_scan`, `ef_search`); any HTTP route, migration, event or `api/openapi.json` change.

## Acceptance criteria
- [x] AC1 Given a stored file and an event with the same hash, then nothing is embedded or written, the event is committed
      and the log says `already stored <path>`.
- [x] AC2 Given a stored file whose content changed and an event with the new hash, then the same `documents` row has the
      new `content_hash`, `title` and `updated_at`, its old chunks are `deleted`, and the new chunks are live with
      `chunk_index` 0..n-1. The log says `replaced <path>: chunks=n`.
- [x] AC3 The replacement is one transaction: if embedding or writing fails, the old chunks stay live and the old hash
      stays, and the offset is committed only on the terms of ADR-120.
- [x] AC4 After a replacement, a vector search returns no chunk of the old version.
- [x] AC5 An old event of a changed file (its hash matches neither the row nor the file) changes nothing, so replaying
      the topic never brings an old version back.
- [x] AC6 A soft-deleted document is left as it is, whatever the event's hash, and the log says so.
- [x] AC7 Recorded run: the real corpus published twice leaves the row counts unchanged and no two live chunks of a
      document share a `chunk_index`.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| The new version has no chunks (empty, headings only) | old chunks soft-deleted, new hash stored, `replaced <path>: chunks=0` | plan: the index follows the file |
| The new version cannot be ingested (not UTF-8, NUL byte, refused by Ollama or Postgres) | skipped as today; old chunks stay | ADR-120 |
| The file changed again after its event | skipped (hash differs from the file); the newer event applies it | ADR-118 |
| A file changed back to an earlier version | replaced like any change | plan |
| A cited chunk is replaced | soft-deleted, the citation stays (ADR-113) | maintainer, 2026-12-10 |
| A file removed or renamed in the corpus | the old document stays and is still searched | out of scope |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | What happens to the old chunks | soft-delete (answered 2026-12-10) | No |
| 2 | Do settings changes trigger re-ingestion | no, content hash only (answered 2026-12-10) | No |
| 3 | A soft-deleted document gets a new hash | leave it: someone deleted it, and an event should not undo that | Yes, at approval |
| 4 | Does a replacement change the final summary line | no: it counts as a stored file; the per-file log tells them apart | No |

## Recorded run (2026-12-10, compose stack, Ollama on the host)
- Dev database, corpus published twice: `ingest` consumed 386 events, 386 already stored; 193 documents and 6489 live
  chunks before and after; 0 duplicate live `(document_id, chunk_index)`.
- Scratch database `rag35_scratch`, two copied pages: stored 18 and 36 chunks; published again, 2 already stored; one
  copy edited, `replaced ...: chunks=19`, 18 old chunks soft-deleted, search returned the new section first.
- The scratch topic replayed from the earliest offset: 6 events, 4 already stored, 2 stale ones skipped, rows unchanged.
- `ingest` idle after restart: 56 MiB (`docker stats`).
