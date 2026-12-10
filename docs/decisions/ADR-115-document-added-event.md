# ADR-115 — The `document.added` event: one topic, one keyed JSON event per file, sent by a command

- **Date:** 2026-12-09
- **Status:** accepted
- **Deciders:** maintainer
- **Ticket:** RAG-3.2

## Context
Ingestion goes through Kafka (ADR-104, ADR-105): something announces each file of the corpus (ADR-114), and a consumer (3.3, 3.4) reads, chunks and embeds it. The contract between the two, and with the admin upload (7.1) that will announce a file later, has to be written down before either side is built. Kafka already runs as one node (ADR-109), and `aiokafka` is already a dependency (the health check uses it).

## Decision
- **Topic** `document.added` (setting `KAFKA_DOCUMENT_ADDED_TOPIC`), created by the command if it is missing: 1 partition, replication factor 1, because one node and one consumer need no more. A topic that already exists is left as it is.
- **Key** the `source_path`, so every event of one file lands in order on one partition. **Value** JSON `{"source_path", "content_hash"}` and nothing else (`app/schemas/document_events.py`, unknown fields refused). `source_path` is relative to the corpus folder with `/` separators, the value `documents.source_path` will hold (ADR-112). `content_hash` is the sha256, lower-case hex, of the file bytes, the value `documents.content_hash` will hold. The event carries no file content: the consumer reads the file from the corpus folder (`CORPUS_DIR`, default `api/assets/corpus`). The upload in 7.1 has no corpus file yet; it will extend the contract then, and adding a field is additive.
- **Trigger** `python -m app.cli --publish-corpus`, run on the host (the corpus is not in the API image, ADR-114): it sends one event per `.md` file, sorted by path, and waits for each acknowledgement. No route and no arq job send it yet.
- **Delivery** at-least-once: `acks=all` and an idempotent producer. Running the command twice sends two events per file on purpose; skipping unchanged files is the consumer's job (3.5).
- **Code** `app/core/events.py` (since RAG-3.3 the package `app/core/events/`, ADR-118) holds an `EventPublisher` protocol and `KafkaEventPublisher`, like `QueueClient` and `ArqQueueClient` in `app/core/queue.py`: the producer connects on first use, and every send and topic call is bounded by a 5 second timeout (closing the producer is not). Two errors, both `EventBusError`: a broker that cannot be reached, or does not answer, is an `EventBusUnavailableError` whose text names `KAFKA_BOOTSTRAP_SERVERS` and never its value; a broker that answered and refused (a bad topic name, a missing permission, a message that is too large) is an `EventBusRejectedError` that names the library's error class, so a running broker is never reported as down. An error that is not a Kafka error is a bug and surfaces as itself. aiokafka's `create_topics` does not raise for a refused topic: it returns an error code per topic, so the code reads that answer (found in review, and checked on the real broker with an invalid topic name). Tests use `FakeEventPublisher`.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| The file content in the event | big messages (broker default limit 1 MB), and the corpus is on disk anyway |
| An arq job or an HTTP route as the trigger | nothing needs one yet; 7.1 adds the upload route |
| Several partitions | one consumer on a 16 GB machine; order per file is free with one |
| Letting the broker create the topic on first send | the partition count would be a broker default, and the topic would depend on a broker setting |
| Another Kafka client | `aiokafka` is installed and worked on Python 3.14 against this broker (spike, RAG-3.2) |

## Consequences
- Accepted cost: a second run duplicates the events; the consumer must tolerate it (3.5).
- Accepted cost: the topic is persistent (`kafkadata`): the events of the first run stay for the consumer, and a consumer that starts at the beginning sees all of them.
- Accepted cost, memory (P4): none added; Kafka already runs (ADR-109) and the producer lives for one command.
- The host command reads `api/.env`: its `KAFKA_BOOTSTRAP_SERVERS` must be the port compose publishes (`localhost:9092` by default).
- Follow-up, resolved in [ADR-118](ADR-118-chunking-and-ingest-consumer.md): the consumer reaches the corpus folder, which is excluded from the API image (`api/.dockerignore`), through a read-only mount in the `ingest` compose service.

## Revisit when
The upload (7.1) needs a payload the corpus folder cannot serve, or ingestion needs more than one consumer.
