# RAG-3.3 — Consumer: chunking with a Markdown-header splitter (size and overlap set)

## Problem
`document.added` events are on Kafka (RAG-3.2, ADR-115, 193 corpus files) and nothing reads them. The scope breakdown
lists 3.3 "Consumer: chunking with a Markdown-header splitter (size and overlap set)", done when "Chunks keep source file
and heading path". Embedding and storing the chunks is 3.4: `chunks.embedding` is NOT NULL (ADR-112), so 3.3 cannot
write a chunk row. This ticket cuts a file into chunks and proves the cut; 3.4 adds embed + store to the same handler.

## Goal / business value
Ranked goal 1 (learn RAG) and goal 2 (measured quality): chunk size and overlap are the first setting every later
technique is compared against (P2), so they are explicit settings, recorded in an ADR, not buried in a library default.

## Scope
- in: a chunker (`MarkdownHeaderTextSplitter`, then `RecursiveCharacterTextSplitter` inside each section, from
  `langchain-text-splitters`, a new runtime dependency approved by the maintainer on 2026-12-09); settings `CHUNK_SIZE`,
  `CHUNK_OVERLAP`, `KAFKA_INGEST_GROUP_ID`; an `EventConsumer` seam next to the publisher in `app/core/events.py`; a
  consumer service that reads each event, reads the file from `CORPUS_DIR`, checks its hash, chunks it and logs the
  count; the long-running command `python -m app.cli --consume-documents`; a compose service `ingest` with the corpus
  mounted read-only (the follow-up ADR-114 left to this ticket); ADR-118; docs.
- **out (explicit):** embedding, writing `documents`/`chunks` rows, a "document ready" event (3.4 and later; the
  maintainer's one-worker idea for chunk + embed + emit is recorded in ADR-118, not built); skipping unchanged files
  (3.5); retries, a dead-letter topic, more than one consumer or partition; any HTTP route, arq job or database
  change; `api/openapi.json`; the automated real-broker e2e test (the `kafka` marker precondition from RAG-3.2 is
  still the maintainer's); stripping NestJS-specific code markers (`@@filename`, `@@switch`) from chunk text.

## Acceptance criteria
- [x] AC1 Given a Markdown file, when it is chunked, then every chunk has `source_path`, `headings` (the ordered path
      of ancestor headings, outermost first, own heading last; empty before the first heading), `chunk_index`
      (0..n-1 per file) and non-empty `content`.
- [x] AC2 No chunk is longer than `CHUNK_SIZE` characters unless one unbreakable token is; chunks of one section
      overlap by at most `CHUNK_OVERLAP`; overlap never crosses a heading boundary.
- [x] AC3 A `#` line inside a fenced code block is not a heading.
- [x] AC4 The consumer, in group `KAFKA_INGEST_GROUP_ID` starting from the earliest offset, reads every event of
      `document.added`, reads `CORPUS_DIR/<source_path>`, accepts it only if its sha256 equals `content_hash`, chunks it,
      logs `source_path` and the chunk count, and commits the offset after the event is handled. It writes nothing
      to Postgres.
- [x] AC5 An event that is not a valid `DocumentAdded`, a missing or unreadable file, or a hash that differs is logged
      with the `source_path` (never file content, D8), counted, committed and the run goes on. A broker that cannot be
      reached ends the command with one stderr line and exit 1.
- [x] AC6 SIGTERM finishes the event in hand, closes the consumer and exits 0; the container stops without SIGKILL.
- [x] AC7 `CHUNK_OVERLAP >= CHUNK_SIZE`, a `CHUNK_SIZE` that is not positive or a negative `CHUNK_OVERLAP` is refused at startup naming
      the settings. (Changed while implementing: overlap 0 is allowed, so "no overlap" can be an eval run, P2.)
- [x] AC8 A recorded run on the compose stack consumes the retained events of the real corpus; each of the 193 files has
      at least one chunk; the total chunk count and the memory of the `ingest` container are recorded (P4).
      Recorded: 386 events (193 files twice), 12978 chunks, no file with zero chunks, 117 MiB. The automated real-broker
      e2e test is **not written**, for the reason RAG-3.2 gave (the `kafka` marker and the `CLAUDE.md` unit row).
- [x] AC9 `--export-openapi` and `--publish-corpus` behave as before; `openapi.json` is not stale.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| Empty file, or only headings | zero chunks, logged as `chunks=0`, committed; a heading-only piece inside a longer file is dropped too (2 of 6491 on the corpus) | plan R2 |
| Text before the first heading | chunk with `headings = []` | plan R2 |
| Section longer than `CHUNK_SIZE` | split with overlap; every piece keeps the section's `headings` | plan R2 |
| Event twice (3.2 runs twice on purpose; the topic is retained) | chunked twice, nothing stored, so harmless; 3.5 dedupes | plan R4 |
| `source_path` escapes `CORPUS_DIR` after resolving (symlink) | refused like an invalid event | plan R4 |
| File changed after the event (hash differs) | skipped with a warning; a newer event carries the new hash | plan R4 |
| Broker dies mid-run | one stderr line, exit 1; uncommitted events are read again on restart (at-least-once) | plan R3 |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Library or hand-written splitter | `langchain-text-splitters` (decided by the maintainer, 2026-12-09) | No |
| 2 | What 3.3 delivers before 3.4 | chunker + consumer, no database write (decided, 2026-12-09) | No |
| 3 | Chunk size and overlap (open in the scope doc) | 1000 and 200 characters, the library's documented example values; bge-m3 reads 8192 tokens, so size is not the limit. The R0 spike prints the chunk-count distribution on the real corpus. Tunable until the baseline is frozen (5.6) | Yes, at approval |
| 4 | Heading levels that split | `#` to `####`, the four levels NestJS docs use (R0 checks on the corpus) | Yes, at approval |
| 5 | Shape of the heading path in `chunks.metadata` (written by 3.4) | `{"headings": ["Controllers", "Routing"]}`, the source file being the `document` row | Yes, at approval: 3.4, 4.3 and 6.6 read it |
| 6 | Where the consumer runs | a new compose service `ingest` from the existing `worker` image target, command `python -m app.cli --consume-documents` | Yes, at approval (a new process, P4) |
