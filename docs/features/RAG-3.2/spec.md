# RAG-3.2 — Kafka topic and producer: one `document.added` event per file

## Problem
The scope breakdown lists 3.2 "Kafka topic and producer: one `document.added` event per file", done when "Each file
produces one event". The corpus is on disk (3.1, `api/assets/corpus/`, 193 files) and Kafka runs in the stack, but
nothing writes to it: only the health check connects (ADR-109). The consumer (3.3, 3.4) has nothing to read.

## Goal / business value
Ranked goal 1 (learn RAG): ingestion goes through Kafka as the project decided (ADR-104, ADR-105). The same event is
what the admin upload (7.1) will publish later, so the event contract is the seam between the two.

## Scope
- in: topic `document.added` (created explicitly, one partition, replication 1); an event publisher in `app/core`
  (protocol, Kafka implementation, in-memory fake for tests, like the queue seam); an event schema
  `DocumentAdded {source_path, content_hash}`; a service that walks the corpus folder and publishes one event per
  `.md` file; a CLI command `python -m app.cli --publish-corpus`; settings for the topic and the corpus folder;
  ADR-115 (topic, key, payload); docs.
- **out (explicit):** the consumer, chunking, embedding and writing `documents`/`chunks` (3.3 to 3.4); skipping files
  that did not change (3.5: a second run sends a second set of events on purpose, the consumer decides); an HTTP
  route or an arq job that publishes (the CLI is the only trigger; 7.1 adds the upload one); retries, a dead-letter
  topic, Kafka authentication or TLS; more than one partition; running the command inside a container (the corpus
  is not in the image, ADR-114); any database change; `api/openapi.json` (no route changes).

## Acceptance criteria
- [x] AC1 Given the corpus folder with N `.md` files and a reachable broker, when `--publish-corpus` runs, then
      exactly N events are on `document.added`, one per file, and the command prints N and exits 0.
- [x] AC2 Each event value is JSON `{"source_path", "content_hash"}`: `source_path` relative to the corpus folder
      with `/` separators (the value `documents.source_path` will hold, ADR-112), `content_hash` the sha256 hex of the
      file bytes. The record key is `source_path`, so one file always lands in order on one partition.
- [x] AC3 Non-Markdown files and folders are ignored; the order of events is sorted by path, so a run is repeatable.
- [x] AC4 The topic exists after the run with 1 partition, and a second run does not fail because it exists.
- [x] AC5 A missing or empty corpus folder exits non-zero with a message that names `./fetch-corpus.sh`; nothing is
      published. An unreachable broker exits non-zero with a message and a traceback-free error; nothing is partly
      reported as success (the count printed is of events the broker acknowledged).
- [x] AC6 Logs and messages carry no file content; paths are allowed.
- [x] AC7 `--export-openapi` and `--export-openapi --check` behave as before (existing tests unchanged and green).
- [x] AC8 Unit tests use a fake publisher and a fake producer (`test_events.py`, `test_corpus_publisher.py`,
      `test_cli_publish.py`), and a recorded run against the compose broker read 193 events back from `document.added`
      (end offset 193, 1 partition, replication 1; first key and hash checked against `shasum -a 256`). The automated
      real-broker e2e test is **not written**: it needs the `kafka` marker and the `CLAUDE.md` unit row change the plan
      makes a precondition (the maintainer's, not done yet), so it is left to a follow-up once that row is changed.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| Broker down | `EventBusUnavailableError`, exit 1, message names the bootstrap server setting, not its value | plan R2 |
| Broker dies after k of N events | exit 1; message says k of N acknowledged | plan R3 |
| Broker refuses (invalid topic name, no permission, message too large) | `EventBusRejectedError`, exit 1, one line naming the Kafka error class; never reported as "cannot reach" (checked: `KAFKA_DOCUMENT_ADDED_TOPIC="bad topic name"` gives `InvalidTopicError`) | review of RAG-3.2 |
| Topic exists with another partition count | left as is, no error (the number is not ours to fix) | plan R2 |
| A file is unreadable | exit 1 naming the path; events already sent stay sent | plan R3 |
| Path with spaces or non-ASCII | published as is in UTF-8 | AC2 |
| Same run twice | N more events (3.5 dedupes by hash) | out of scope |
| Symlink in the corpus | not followed (the fetch script writes none) | plan R3 |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | What triggers the producer | the CLI command; no route, no arq job (7.1 adds the upload trigger) | Yes, at approval |
| 2 | Event payload | path and hash only, no file bytes; the consumer reads the file from the corpus folder. Binds 3.3 and 7.1 (an upload has no corpus file yet, 7.1 decides then) | Yes, at approval |
| 3 | Partitions | 1: one consumer, 16 GB machine, order per file is free | No |
| 4 | Topic name as a setting | `KAFKA_DOCUMENT_ADDED_TOPIC`, default `document.added`; corpus folder `CORPUS_DIR`, default `api/assets/corpus` | No |
| 5 | Delivery guarantee | `acks=all`, idempotent producer, at-least-once; duplicates are the consumer's problem (3.5) | No |
