# RAG-1.3 — Compose stack with pgvector, Redis, Kafka and Ollama

## Problem
The stack cannot hold embeddings or ingestion events: the database image has no pgvector, there is no Kafka, and
nothing says how the backend reaches Ollama.

## Goal / business value
Ranked goal 1 (learn and practise RAG): the infrastructure every later phase needs. Non-negotiables P1 (all local)
and P4 (fits 16 GB).

## Scope
- in: pgvector replaces PostGIS; migrations squashed into one initial revision with the `vector` extension; a Kafka
  broker; Ollama on the host, reachable from the containers; `OLLAMA_LLM`, `OLLAMA_EMB`, `VECTOR_DIMENSION` in the env
  templates.
- **out (explicit):** reading these variables in `Settings`, LangChain, `/health` dependency checks (1.5); topics,
  producers, consumers and any Kafka Python client (3.x); vector columns and indexes (2.2); an Ollama container;
  pulling models (1.4, done); Neo4j; converting data from the PostGIS volume.

## Acceptance criteria
- [ ] AC1 Given a clean checkout with env files, when `docker compose up -d --build` runs, then every service starts
      and `db`, `redis` and `kafka` report healthy.
- [ ] AC2 Given the running stack, then the database has the `vector` extension, no `postgis` extension, and
      `alembic check` reports no difference.
- [ ] AC3 Given an empty database, when it migrates up, down to base and up again, then each step succeeds.
- [ ] AC4 Given the running stack, then a topic can be created, produced to and consumed from inside the Kafka
      container, and the broker is also reachable on its published host port.
- [ ] AC5 Given Ollama running on the host, then the API container lists `qwen3:8b` and `bge-m3` at
      `http://host.docker.internal:11434`.
- [ ] AC6 `./set-ports.sh <BASE>` publishes Kafka on BASE+4.
- [ ] AC7 The memory cost of the stack is measured and recorded (P4).

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| existing PostGIS volume | not used and not deleted: the new database volume has a new name | plan |
| database already at `0003_drop_unused` | `alembic upgrade` fails loudly; reset the database (RUNBOOK) | maintainer chose the squash |
| Ollama not running | the stack still starts; the RUNBOOK says how to check Ollama | maintainer chose host Ollama |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Where does Ollama run? | on the host | answered 2026-12-04 |
| 2 | How is PostGIS removed from the frozen history? | squash into one initial revision | answered 2026-12-04 |
| 3 | `VECTOR_DEMENTION` or `VECTOR_DIMENSION`? | `VECTOR_DIMENSION` | answered 2026-12-04 |
