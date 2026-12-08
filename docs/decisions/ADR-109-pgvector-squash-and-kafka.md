# ADR-109 — Replace PostGIS with pgvector, squash the migrations once, add one Kafka node

- **Date:** 2026-12-04
- **Status:** accepted; its one-time squash clause was used a second time by ADR-111
- **Deciders:** maintainer
- **Ticket:** RAG-1.3

## Context
Embeddings need pgvector, and nothing uses PostGIS. The first revision, declared frozen, created the `postgis` extension, so it could not run on a pgvector image. Ingestion (Phase 3) needs Kafka. There is no data to keep: the databases hold seeded samples.

## Decision
- The database image is `pgvector/pgvector:0.8.7-pg16-bookworm`, in `docker-compose.yml` and `api/tests/utils/db.py`.
- Revisions `0001`, `0002` and `0003` are squashed into one `0001_init`, which creates the `vector` extension. This is a one-time exception: from here, every schema change is a new revision.
- The compose database uses a new volume, `pgvectordata`.
- Kafka is one `apache/kafka` node in KRaft mode (broker and controller), heap limited to 512 MB, on port BASE+4 (extends ADR-106).

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| Delete one line in `0001` and add a `0004` | the maintainer preferred a clean history |
| An image with both PostGIS and pgvector | a custom image to keep PostGIS, which nothing uses |
| ZooKeeper | not needed in KRaft mode |

## Consequences
- Accepted cost: a database at the old head cannot upgrade. The old `pgdata` volume is neither read nor deleted.
- Accepted cost: Kafka and its host port have no authentication; the port is published on `127.0.0.1`.
- Accepted cost, memory, measured on 2026-12-04 with `docker stats` just after start: client 332 MiB, kafka 284 MiB, api 78 MiB, worker 41 MiB, db 35 MiB, redis 4 MiB, about 0.8 GiB. The Kafka healthcheck starts a short-lived JVM (64 MB heap) every 15 s, which these figures may not include. Host Ollama (`ollama ps`): `qwen3:8b` 5.1 GB and `bge-m3` 0.7 GB, loaded together. That fits 16 GB, but with the usual desktop applications open the machine had 20% memory free and 9.8 GB of swap in use.
- Follow-ups: Langfuse (5.5) and a reranker (6.2) add to this; measure again then.

## Revisit when
The stack no longer fits in memory.
