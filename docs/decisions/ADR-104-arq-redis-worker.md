# ADR-104 — Run background jobs with arq on Redis

- **Date:** 2026-12-03 (recorded retroactively, not re-litigated)
- **Status:** accepted
- **Deciders:** maintainer
- **Ticket:** none

## Context
The starter kit has an arq worker. The scope breakdown names Kafka for document ingestion events and Redis as the queue.

## Decision
Background jobs use arq on Redis. Kafka is planned for ingestion events and is not in the code yet.

## Consequences
- Accepted cost: two messaging systems once Kafka arrives, which counts against the 16 GB limit.

## Revisit when
Ingestion is built (Phase 3). Answered in [ADR-118](ADR-118-chunking-and-ingest-consumer.md) (RAG-3.3): arq stays for Redis jobs and the Kafka consumer is its own process, the `ingest` service.
