# RAG-7.4 — End-to-end test of ingestion on a real Kafka broker

## Problem
Every test of the ingestion flow today puts a fake in place of Kafka (`FakeEventPublisher`, `FakeEventConsumer`, `tests/utils/events.py`); the eval ingests the corpus with a `FakeEventConsumer` too (ADR-129). Nothing proves that what the real `KafkaEventPublisher` writes is what the real `KafkaEventConsumer` reads, that the topic is made, that the key and the JSON survive the wire, or that a committed offset is not read again. The scope breakdown held this task back until the whole flow existed: it does since RAG-7.1 (upload route, ADR-152) and RAG-7.2 (upload page, ADR-153).

## Goal / business value
Goal 1 (learn and practise RAG): the whole ingestion flow, route to Kafka to `ingest` to Postgres, is run once for real by a test, which is the point of the Kafka piece of this project. Goal 2 is untouched: no eval score, `scores.json` or frozen setting moves (P2). P1 holds: a local container, no cloud. P4: the broker runs only while the e2e tests do.

## Scope
- in: one e2e test module that starts a real Kafka container, runs the real publishers (`CorpusPublisherService` over `KafkaEventPublisher`, and the app's `POST /api/v1/documents`), the real `KafkaEventConsumer` inside the real `run_document_consumer`, and the real `SqlDocumentStore` on a real Postgres; it checks the stored rows and the committed offsets. A Kafka container helper and fixture, mirroring Neo4j and Redis; the image pin test; docs.
- **out (explicit):** a real Ollama or bge-m3 (the embeddings are `WordEmbeddings`, the one boundary left fake, rule 9 of `testing-python.md`); running `--consume-documents` as its own OS process (needs an embeddings server; the in-process call is the same code path under the CLI's signal handling); the web client or the `/upload` page (no browser test, ADR-153); changes to app code, settings, topics or the event schema; CI files (T4: a CI change is its own PR with a human). Note the effect: `ci.yml` runs a plain `pytest`, which collects `tests/e2e`, so these tests run in CI once merged (question 4); the `chat.turn.completed` topic and the `memory` consumer; Kafka failure paths (a dead broker is already covered by unit tests of the clients and by 7.1's 503 test); the eval re-run (7.3).

## Acceptance criteria
- [x] AC1 Given a Kafka container, when `KafkaEventPublisher` makes a topic and sends a `DocumentAdded` event, then `KafkaEventConsumer` in a new group reads the same key and JSON bytes and can commit the offset.
- [x] AC2 Given a corpus folder of two Markdown files, when `CorpusPublisherService` publishes it through the real publisher and the real consumer service runs until both events are committed, then `documents` holds both source paths, each with live chunks that have a 1024-dimension embedding, and the summary says 2 files stored, 0 skipped.
- [x] AC3 Given those events are committed and a third event is then published, when a second consumer of the same group reads the topic, then the first event it gets is the third one (by key and offset); and a consumer of a new group reads all three.
- [x] AC4 Given an admin signed in through `POST /api/v1/auth/sign-in`, when it uploads a `.md` file to `POST /api/v1/documents` on an app wired to the real publisher, then the answer is 202 and the consumer stores `uploads/<name>.md` with live chunks whose text is the file's, read from the `File` row.
- [x] AC5 Given that upload is stored, when the admin uploads the same name with other bytes, then the old chunks are soft-deleted and the new ones live (ADR-121), and the event of the first upload never brings the old text back: read again by a new group, it is skipped on its hash and the live chunks stay the new ones.
- [x] AC6 Given an event on the topic that is not a valid `DocumentAdded`, followed by a valid one, when the consumer runs, then the first is skipped and committed and the second is stored (a bad message does not block the partition, ADR-118).
- [x] AC7 The tests fail, never skip, when Docker is down or the broker does not start in time, and the container is stopped either way; they leave no container, topic or database behind that a second run cannot cope with; every wait is bounded.
- [x] AC8 lint, mypy, format, the unit tests and the new e2e tests pass (`-m e2e` as a whole has 5 errors in the Redis tests of `test_worker_arq.py`, on this machine and on `main` alike: nothing listens on `localhost:6379`); no app file changed; no `api/openapi.json` change.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| Two test runs on one broker | each test names its own topic and group (`document.added.<hex>`, `ingest.<hex>`), so an earlier run's events are never read | plan R2 |
| Broker slow to join the group | polls and waits are bounded (`asyncio.timeout`), a timeout fails the test with what was seen, never hangs | testing.md rule 5 |
| The autouse `offline_turn_events` fixture fakes `app.main.KafkaEventPublisher` | the test puts the real class back for its own app | plan R3 |
| An `uploads/` event with a `file_id` and the unchanged-bytes event of a re-upload | the old hash fails the lookup and is skipped, or the same hash is "already stored" | ADR-121, ADR-152 |
| Container start times out | `pytest.fail` with the Docker error, container stopped by the registered callback | `tests/utils/neo4j.py` |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Which image: the compose one (`apache/kafka:4.3.2`, already pulled, same broker as the stack) or testcontainers' default `confluentinc/cp-kafka:7.6.0` (a new pull, about 1 GB, a different broker)? | The compose image through a generic container, pinned by a test like Neo4j's; if its advertised address cannot be made to work in R1's first experiment, fall back to `KafkaContainer(...).with_kraft()` on cp-kafka and say so in the PR | No (assumption stated; R1 finds out) |
| 2 | Consumer in-process or as `python -m app.cli --consume-documents`? | In-process `run_document_consumer`: the CLI builds Ollama embeddings that a test cannot replace without a fake HTTP server | No |
| 4 | CI runs a plain `uv run pytest` and so will start the Kafka container on every PR (4 to 5 minutes today, limit 20). Keep that? | Yes, because an e2e test that CI never runs proves little; if not wanted, a separate CI PR excludes it | **Yes** (a human reads the draft PR's CI time) |
| 3 | Mark 7.4 "Done" in the scope breakdown doc? | Left to the human after merge; this PR does not edit the shared doc | No |
