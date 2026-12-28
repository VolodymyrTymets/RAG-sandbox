# api

The backend of the RAG sandbox, a local RAG over the NestJS docs: a Python 3.14 + FastAPI REST API (`/api/v1`) with an arq background worker.

**Today** it has what the starter kit provided: password sign-in, JWT access and refresh tokens, `ADMIN` and `CLIENT` roles, file storage in Postgres, seed data, a real-database test base, a dependency health check and LangChain clients for Ollama. Since RAG-4.2 `POST /api/v1/chat/stream` answers from the stored chunks.
Since RAG-3.2 one command sends a `document.added` Kafka event per corpus file: `uv run python -m app.cli --publish-corpus` (Kafka up, corpus fetched by `../fetch-corpus.sh`, see [ADR-115](../docs/decisions/ADR-115-document-added-event.md)).
Since RAG-3.3 the `ingest` service (`uv run python -m app.cli --consume-documents`, or `docker compose up -d ingest`) reads those events and cuts each file into chunks that keep their source file and heading path ([ADR-118](../docs/decisions/ADR-118-chunking-and-ingest-consumer.md)).
Since RAG-3.4 it also embeds the chunks with bge-m3 and stores them in Postgres ([ADR-120](../docs/decisions/ADR-120-embed-and-store-chunks.md)).
**Not built yet:** re-ingestion of changed files, a search endpoint, sources and history for the chat, evaluation. See [what is planned](../docs/ARCHITECTURE.md#planned-not-built-yet).

Run the commands below from `api/`. The [runbook](../docs/RUNBOOK.md) and `CLAUDE.md` give the same commands as run from the repo root.

## Run it with Docker
The whole stack, client included, is started from the repo root: see the [runbook](../docs/RUNBOOK.md). The one-off `migrate` service migrates and seeds the database before the API starts.

## Run it with uv
The API and the worker run on your machine and need Postgres (with pgvector) and Redis on `localhost`, as set in `.env.example`.
```bash
uv sync                                # Python 3.14 is fetched if missing
cp .env.example .env
uv run alembic upgrade head
uv run python -m app.cli --setup-checkpointer   # the chat's memory tables (RAG-6.12); the app does not create them
uv run python -m app.cli --setup-memory-store   # the long-term memory tables (RAG-6.13); the app does not create them
uv run python -m app.seeds            # the app does not seed on start
uv run api                             # the API on PORT (default 3001)
uv run arq app.worker.WorkerSettings   # the worker, in a second terminal
```

## Check it
```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest -m "not db and not redis"   # no Docker needed
uv run pytest                             # everything (needs Docker)
```
CI runs lint, format check, type check and the full test suite on every pull request.

## API contract
`openapi.json` is generated. After a route or schema change, regenerate it:
```bash
uv run python -m app.cli --export-openapi
```

## Calling it from the client
`CORS_ORIGINS` names the origin of the [client](../client/README.md), `http://localhost:3000` by default. `../set-ports.sh` rewrites it.

## Where to read next
- [Runbook](../docs/RUNBOOK.md): how to run and troubleshoot.
- [Architecture](../docs/ARCHITECTURE.md): what exists, where code belongs, known landmines.
- [Backend conventions](../.claude/rules/api-conventions.md): layers, transactions, errors, tables, tests.
- [Decisions](../docs/decisions/): the ADRs. Four-digit ADR numbers cited in code comments belong to the starter kit and are not in this repo.
- [CLAUDE.md](../CLAUDE.md): the rules for contributors and agents.
