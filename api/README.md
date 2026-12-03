# api

The backend of the RAG sandbox, a local RAG over the NestJS docs: a Python 3.14 + FastAPI REST API (`/api/v1`) with an arq background worker.

**Today** it has what the starter kit provided: password and OTP sign-in, JWT access and refresh tokens, `ADMIN` and `CUSTOMER` roles, file storage in Postgres, seed data and a real-database test base.
**Not built yet:** ingestion, search and chat (Ollama, pgvector, Kafka, LangChain, evaluation). See [what is planned](../docs/ARCHITECTURE.md#planned-not-built-yet).

Run the commands below from `api/`. The [runbook](../docs/RUNBOOK.md) and `CLAUDE.md` give the same commands as run from the repo root.

## Run it with Docker
```bash
cp .env.development.example .env.development   # then set JWT_SECRET and JWT_REFRESH_TOKEN_SECRET to two different 32+ character values
docker compose up -d --build
curl localhost:3001/api/v1/health               # {"status":"ok"}
docker compose down                             # adding -v deletes the database
```
This starts Postgres (PostGIS), Redis, the API and the worker. The API container migrates and seeds the database before it serves.

If a port is already taken, `./set-ports.sh <BASE_PORT>` moves the host ports of the API, Postgres and Redis.

## Run it with uv
The API and the worker run on your machine and need Postgres (with PostGIS) and Redis on `localhost`, as set in `.env.example`.
```bash
uv sync                                # Python 3.14 is fetched if missing
cp .env.example .env
uv run alembic upgrade head
uv run poc-base-fast-api               # the API on PORT (default 3001)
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
`CORS_ORIGINS` in the env examples allows ports 5173 and 5174, but the [client](../client/README.md) runs on 3000. Add `http://localhost:3000` to it in your env file.

## Where to read next
- [Runbook](../docs/RUNBOOK.md): how to run and troubleshoot.
- [Architecture](../docs/ARCHITECTURE.md): what exists, where code belongs, known landmines.
- [Backend conventions](../.claude/rules/api-conventions.md): layers, transactions, errors, tables, tests.
- [Decisions](../docs/decisions/): the ADRs. Four-digit ADR numbers cited in code comments belong to the starter kit and are not in this repo.
- [CLAUDE.md](../CLAUDE.md): the rules for contributors and agents.
