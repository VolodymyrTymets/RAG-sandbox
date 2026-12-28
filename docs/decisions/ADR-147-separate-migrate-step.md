# ADR-147 — Migrate and seed in a one-off step, not at container or app start

- **Date:** 2026-12-23
- **Status:** accepted; the `migrate` command also runs `python -m app.cli --setup-checkpointer` since RAG-6.12 (ADR-150), and `python -m app.cli --setup-memory-store` since RAG-6.13 (ADR-151): the app still never migrates
- **Deciders:** maintainer
- **Ticket:** none (chore)

## Context
The API image's entrypoint ran `alembic upgrade head` and the seeds before the server, and the app's lifespan ran the seeds again. With several replicas they would all migrate at once. The seed runner takes an advisory lock; the migrations take none.

## Decision
The entrypoint only waits for Postgres and runs its command, and the app does not seed. A one-off run of the same image, `alembic upgrade head && python -m app.seeds`, owns both. In compose it is the `migrate` service, and `api` and `ingest` depend on it with `service_completed_successfully`. A deploy would run the same command as its own job.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| Keep it in the entrypoint behind `RUN_MIGRATIONS` | every replica migrates unless each deploy remembers to turn it off |
| A lock around the migrations | replicas still start with the schema change, and a failed migration still crash-loops each of them |
| Keep seeding in the app's lifespan | the seeds would still have two owners |

## Consequences
- Positive: one process changes the schema; a failure shows in one place and the API does not start.
- Accepted cost: `docker run` of the image and a host run need the step first. One more short-lived container, no standing memory (P4).
- Follow-ups: none.

## Revisit when
A deploy target exists and needs migrations and seeds as separate jobs.
