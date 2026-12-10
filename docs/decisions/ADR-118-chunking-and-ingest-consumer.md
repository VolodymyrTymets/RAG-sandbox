# ADR-118 — Chunk by Markdown heading then by length, and read `document.added` in a separate `ingest` process

- **Date:** 2026-12-09
- **Status:** accepted
- **Deciders:** maintainer
- **Ticket:** RAG-3.3
- **Since RAG-3.4:** the chunks are embedded and stored, and re-reading old events is harmless because a stored file is
  skipped ([ADR-120](ADR-120-embed-and-store-chunks.md)).
- **Since RAG-3.5:** a changed file is replaced; an old event stays harmless because its hash no longer matches the file
  ([ADR-121](ADR-121-replace-chunks-of-a-changed-file.md)).

## Context
RAG-3.2 puts one `document.added` event per corpus file on Kafka (ADR-115) and nothing reads it. 3.3 cuts a file into chunks that keep their source file and heading path; 3.4 embeds and stores them. `chunks.embedding` is NOT NULL (ADR-112), so 3.3 cannot write a row: it chunks, logs the count, and 3.4 extends the same handler. Chunk size and overlap were an open question in the scope breakdown, and they are the first setting every later technique is compared with (P2). ADR-104 said to revisit "when ingestion is built" whether arq alone is enough, and ADR-114 left to this ticket how the corpus reaches a container.

## Decision
- **Library.** `langchain-text-splitters` (runtime dependency, approved by the maintainer on 2026-12-09, version 1.2.0, typed, only itself added to the lockfile): `MarkdownHeaderTextSplitter` splits at headings, then `RecursiveCharacterTextSplitter.split_documents` splits a long section by length, so overlap applies inside a section and never crosses a heading (documented library behaviour, covered by a test).
- **Size and overlap.** `CHUNK_SIZE=1000`, `CHUNK_OVERLAP=200` characters, settings, validated (`overlap < size`; overlap 0 is allowed so "no overlap" can be a run). These are the library's documented example values, chosen without a measured reason; bge-m3 reads 8192 tokens, so size is not the limit. Measured on the 193 files: 6489 chunks, length min 22, median 786, max 1000, 38 under 100 characters, none without a heading path (2 heading-only pieces dropped). They stay tunable until the baseline is frozen (5.6); after that a change is a new run (P2).
- **Headings.** Levels `#` to `####`, the four the NestJS docs use. The heading line stays in the chunk text. `#` lines inside a code fence are not headings (checked: 59 fenced `#` lines in the corpus, 0 leaked). A piece made of heading lines alone is dropped: it says nothing its path does not.
- **Shape, written by 3.4.** `chunks.chunk_index` counts from 0 per document in reading order; `chunks.metadata = {"headings": [<outermost>, ..., <own>]}`, empty before the first heading; the source file is the `document` row. 3.4, 4.3 (sources) and 6.6 (filters) read this.
- **Library quirk, not changed.** The header splitter writes a Markdown hard break (`"  \n"`) after a heading line. It is kept: changing the text would be a decision of its own, taken with the eval (P2).
- **Kafka settings.** Every value the app gives its Kafka clients is a `kafka_*` field of `app/config.py` with a description (timeout, acks, idempotence, topic partitions and replication, offset reset, poll and idle-check waits; asked for in review). The defaults are the values used before, so behaviour is unchanged; boot refuses idempotence without `acks=all`. `enable_auto_commit=False` stays in the code, not in settings: the consumer commits after it handles an event, and switching it on would lose events. The health probe keeps the timeout shared by all probes.
- **Consumer.** `EventConsumer` next to `EventPublisher` in the package `app/core/events/` (`protocols.py`, `publisher.py`, `consumer.py`; the commands are one module each in `app/cli/`, both splits asked for in review) (`poll`, `commit`, `close`; `KafkaEventConsumer` connects on first use, `FakeEventConsumer` for tests). `auto_offset_reset="earliest"`, `enable_auto_commit=False`, group `KAFKA_INGEST_GROUP_ID` (`document-ingestion`). `poll` waits at most one second, so an idle consumer sees a stop request; a blocking `getone()` is not used because it would ignore SIGTERM while idle.
- **A dead broker is detected, not assumed.** aiokafka 0.15 retries a lost broker forever and only logs, so `getmany` returns nothing and the consumer would idle for good (measured: 25 empty polls and 384 log lines in 40 s, no exception). After 10 seconds without an event `poll` asks the broker for its metadata; any `KafkaError` or timeout from that is `EventBusUnavailableError`. Measured on the real broker: the command exits 1 with one line about 6 seconds after the broker stops.
- **What happens to a bad event.** An event that is not a valid `DocumentAdded`, a file that is missing, unreadable, not UTF-8 or whose sha256 differs from the event, a path that resolves outside the corpus (a symlink), or a path the operating system refuses (a NUL byte, which `DocumentAdded` lets through: found in self-review, it ended the process before the commit and a restart read the same event for ever) is logged with its `source_path` (an unparseable event: its key and offset), counted, committed, and the run goes on. Never the file text or the raw value (D8). There is no dead-letter topic: a skipped event is lost until the topic is replayed. A bug in the chunker is not caught: the process stops, `restart: on-failure` starts it, and it reads the same event again. That is loud on purpose (D5) and accepted for a sandbox.
- **Where it runs.** `python -m app.cli --consume-documents`, as the compose service `ingest`: the `worker` image target with another command, `restart: on-failure`, the corpus mounted read-only at `/app/assets/corpus` (it is not in the image, ADR-114), `KAFKA_BOOTSTRAP_SERVERS=kafka:19092`. It checks at start that the corpus has Markdown files (a bind mount of a folder missing on the host is an empty folder) and exits 1 naming `./fetch-corpus.sh`. Its log is the JSON format of the API and the worker; it prints `consumed N events, M chunks, K skipped` when it ends. SIGTERM finishes the event in hand: measured, an idle `docker compose stop` took 0.73 s and exited 0.
- **Memory (P4), measured:** the `ingest` container used 117 MiB (`docker stats`, idle after 386 events), next to Kafka 419 MiB, the API 120 MiB and Postgres 33 MiB.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| A hand-written splitter | shows more of how it works (goal 1), but the maintainer chose the library; the splitter is one small class, so it can be replaced behind `MarkdownChunker` |
| The consumer as an arq job in the `worker` | arq jobs come from Redis; a Kafka read loop is a long-lived process with its own offsets. This is ADR-104's revisit: arq stays for Redis jobs, Kafka gets its own process |
| One worker that chunks, embeds and emits "document ready" (the maintainer's idea in the scope doc) | not built: 3.3 and 3.4 are separate tickets. The unit it would move is `DocumentConsumerService._handle`, so 3.4 and 7.1 can decide without redoing this |
| Auto-commit | a crash after the commit would lose the event |
| Committing only after a success | one bad file would block the only partition for good |
| Stripping the splitter's `"  \n"` | changes chunk text with no eval behind it |

## Consequences
- Accepted cost: a new long-running container, about 117 MiB.
- Accepted cost: events skipped after a bad file are lost until a replay (reset the group's offsets, `docs/RUNBOOK.md`).
- Accepted cost: the retained events of earlier `--publish-corpus` runs are read again by a new group (the topic holds the two runs RAG-3.2 made: 386 events for 193 files); nothing is stored, so it is harmless, and 3.5 dedupes by hash.
- Follow-up: 3.4 stores the chunks in the same handler; the embedding call (Ollama) and the database session arrive there, with the retry policy they need.
- Resolves the follow-up of ADR-114 (how the corpus reaches a container) and of ADR-115 (how the consumer reaches the corpus).

## Revisit when
The first eval run shows chunks too small or too big (before 5.6), the maintainer's one-worker design is wanted (3.4, 7.1), or a skipped event turns out to matter.
