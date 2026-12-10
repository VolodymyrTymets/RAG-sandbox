# ADR-120 — Embed the chunk text with bge-m3 and store one file per transaction in the `ingest` consumer

- **Date:** 2026-12-10
- **Status:** accepted
- **Deciders:** maintainer
- **Ticket:** RAG-3.4

## Context
RAG-3.3 chunks each corpus file and logs the count (ADR-118). `chunks.embedding` is NOT NULL (ADR-112), so a row can
only be written with its vector. The topic keeps old events, and `documents.source_path` is unique, so the consumer
meets files it has already stored. What text is embedded is a baseline setting that every later technique is compared
with (P2).

## Decision
- **What is embedded:** the chunk's `content` only, as the chunker made it. The first piece of a section holds its own
  heading line; ancestor headings, and the heading of later pieces of a long section, are not added. The heading path is
  stored in `chunks.metadata`. Contextual embeddings are a technique of their own (6.9).
- **Where:** `DocumentConsumerService._handle`, in the same process that chunks. No "document ready" event: nothing
  reads one.
- **How:** `aembed_documents` in batches of `EMBEDDING_BATCH_SIZE` (32), with no database session open. A count or
  length that differs from the chunks and `VECTOR_DIMENSION` is a `RuntimeError`, as in `RetrievalService`.
- **Store:** `DocumentStore` (`SqlDocumentStore`) writes the `documents` row and all its `chunks` in one transaction and
  commits itself: the command has no route, which is a departure from "services flush, routes commit". `title` is the
  first heading of the file's chunks.
- **A stored file is left alone**, whatever hash its event carries (maintainer's choice, 2026-12-10); a different hash
  is logged as a warning. The lookup does **not** filter `deleted`, a departure from "every query filters the flag": the
  unique index covers soft-deleted rows too.
- **Failures:** Ollama or Postgres that cannot be reached ends the command with one line and exit 1 before the offset is
  committed; `restart: on-failure` is the retry, as for a dead broker. A file holding a NUL byte is skipped like any bad
  file (Postgres cannot store it, so it would fail for ever).
- **Tracing:** the command calls `forbid_cloud_tracing` before it builds the embeddings client (P1).

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| Prefix the heading path to the embedded text | a second change in the baseline; 6.9 measures it |
| Replace the chunks of a changed file now | that is 3.5; soft-deleted vectors would also stay in the HNSW index, which is not partial |
| Re-embed on every event | embeds the corpus again for each publish and leaves dead rows |
| Retries inside the process | the restart policy already does it, and the offset keeps the event |
| One commit per chunk | a crash leaves half a file that "already stored" would then never repair |
| A "document ready" event | no consumer; additive later (7.1) |

## Consequences
- Accepted cost: after a changed file or a changed `CHUNK_SIZE` / `CHUNK_OVERLAP`, the old chunks stay until 3.5 or
  until the corpus tables are cleared by hand (`docs/RUNBOOK.md`).
- Accepted cost: with Ollama down, `ingest` restarts again and again until it is back.
- Open, for the maintainer: an error that Ollama or Postgres raises for **one particular chunk** every time (an HTTP 500
  from the model, a rejected vector) is treated the same way, so it would block the partition until someone acts. It did
  not happen on the pinned corpus (193 of 193 stored). Skipping such a file instead is a change of failure policy.
- Accepted cost: on a new database `ingest` can start before the API has migrated it, and restarts until the tables
  exist.
- Measured on 2026-12-10, 193 files: 6489 chunks stored in 7 min 39 s; the largest file (343 chunks) took 26 s, close
  to the 30 s stop grace (a kill there stores nothing and the event is read again). `chunks` with its indexes is 92 MB,
  of which the HNSW index is 51 MB (the ADR-112 follow-up).
- Accepted cost, memory (P4), measured: `ingest` 196 MiB at the end of the run; bge-m3 in Ollama 0.69 GB; qwen3:8b,
  loaded for a chat question afterwards, 5.6 GB.
- Seen, not acted on: for "How do I create a guard in Nest?" none of the five nearest chunks mentions `CanActivate`, and
  the model answered with an interface that does not exist. Retrieval quality is measured from 5.3 on.

## Revisit when
3.5 is built, the first eval run (5.6) shows retrieval missing for lack of headings, or a second reader of ingestion
results appears (7.1).
