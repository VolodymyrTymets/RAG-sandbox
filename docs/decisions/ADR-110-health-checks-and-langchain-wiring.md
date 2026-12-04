# ADR-110 — Check dependencies in /health, add /health/live, wire LangChain to Ollama

- **Date:** 2026-12-04
- **Status:** accepted
- **Deciders:** maintainer
- **Ticket:** RAG-1.5

## Context
`/api/v1/health` answered a static `ok`. Task 1.5 asks it to check Postgres, Redis, Kafka and Ollama, and to wire LangChain to the models. Tests and the container tests used the route to ask only "is the process up".

## Decision
- `GET /api/v1/health` runs one probe per dependency at the same time, each limited to 2 seconds. All pass: 200 with `checks`. Any fails: 503 with the new error code `SERVICE_UNAVAILABLE` and one `{check, status}` detail each.
- `GET /api/v1/health/live` is the static answer. It looks at nothing.
- Probes live in `app/core/health.py`. `HealthService` takes probes and the engine, not an `AsyncSession`: the database is one of the things asked about. This departs from the usual service shape for this one service.
- Only the errors in `DEPENDENCY_ERRORS` mean "down". Anything else is a bug and is a logged 500. The log names the check and the exception type, never its text.
- Ollama is up when it lists the configured models. `/health` never loads a model.
- Dependencies: `langchain-ollama` (brings `langchain-core`), `ollama`, `aiokafka`. `aiokafka` ships no types, so `api/stubs/aiokafka` types the calls the code makes.
- `langchain-core` brings LangSmith, a cloud tracing client. The app refuses to start when `LANGSMITH_TRACING`, `LANGCHAIN_TRACING` or a `_V2` form is on.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| 503 with no liveness route | tests and "is it up" would need every dependency |
| Always 200 with a status per check | a script cannot tell healthy from broken |
| `confluent-kafka` | its asyncio use is less natural in FastAPI |
| The `langchain` umbrella package | nothing uses it yet |
| Ignoring missing `aiokafka` types in mypy | it would switch checking off instead of adding the types |

## Consequences
- Accepted cost: a hanging Postgres makes `/health` take about 4 s, not 2: SQLAlchemy spends up to 2 s more closing the stuck connection. Kafka and Redis answer in 2 s.
- Accepted cost: `aiokafka` logs the broker address itself when it cannot connect. No password is involved.
- Accepted cost: the Postgres probe takes a connection from the pool the requests use. With the pool exhausted, `/health` can report `postgres` down while the server is fine.
- Accepted cost: `/health` is unauthenticated and opens connections on each call. Ports are published on `127.0.0.1`.
- Accepted cost, memory, `docker stats` on the `api` container: 78 MiB before, 113 MiB with LangChain, 127 MiB with the Kafka client and after health calls.
- `langsmith` also brings `httpx2`, which Starlette's `TestClient` now uses.
- Follow-ups: the worker has no health check; the `api` service has no Docker healthcheck.

## Revisit when
A dependency is added, or Langfuse tracing (5.5) needs LangChain callbacks.
