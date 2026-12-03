# Architecture

> What the system **is** and where code belongs. Update in the same PR as any structural change (rule E1).

## Repo layout
| Path | What lives here | Deployable? | Owner |
|------|-----------------|-------------|-------|
| `api/app/` | FastAPI app: `routers/`, `schemas/`, `services/`, `models/`, `core/`, `seeds/`, `workers/` | yes (API and arq worker) | developer |
| `api/migrations/` | Alembic revisions | with the API | developer |
| `api/tests/` | `unit/`, `integration/`, `e2e/` | no | developer |
| `client/` | Next.js app (App Router, Tailwind). Still the `create-next-app` scaffold | yes | developer |
| `docs/` | These documents and ADRs | no | developer |

## Where data truth lives
Postgres is authoritative for accounts, roles, profiles, notifications and uploaded files (file bytes are stored in the database). Redis holds the arq job queue and nothing authoritative.

## Boundaries and contracts
| Boundary | Format | Source of truth | Generated output (never hand-edited) | Regeneration command |
|----------|--------|-----------------|--------------------------------------|----------------------|
| client to API | REST, JSON, `/api/v1` | routers and Pydantic schemas | `api/openapi.json` | `uv --directory api run python -m app.cli --export-openapi` |
| API to worker | arq jobs over Redis | `api/app/core/queue.py` | none | none |
| API to database | SQLAlchemy async (asyncpg) | `api/app/models/` and `api/migrations/` | none | none |

## Environments
| Env | URL | Database | Who may touch it |
|-----|-----|----------|------------------|
| local | API `localhost:3001`, client `localhost:3000` | Postgres from `api/docker-compose.yml` | anyone |
| staging | none | | |
| production | none (out of scope) | | **not the agent** (rule C5) |

## Key flows
### 1. Sign-in
`POST /api/v1/auth/sign-in` (password) or `/auth/otp/verify` (OTP) returns an access and a refresh token. `/auth/refresh` takes the refresh token in the `x-refresh-token` header. The database stores a sha256 of the refresh token.

### 2. Boot
The API container waits for Postgres, runs migrations and seeds, then serves. The worker never migrates. A failed seed stops the boot.

## Planned, not built yet
From the scope breakdown: Ollama (`qwen3:8b`, `bge-m3`, 1024 dimensions), pgvector, Kafka ingestion (`document.added`), LangChain retrieval, SSE chat, Ragas and Langfuse evaluation, Neo4j for GraphRAG only. None of these is in the code today.

## External integrations
| Service | Purpose | Failure mode | Sandbox available? |
|---------|---------|--------------|--------------------|
| Sentry | error reporting, off when `SENTRY_DSN` is blank or `APP_ENV=local` | errors not reported | leave off (local-only rule) |

## Known constraints and landmines
- `CORS_ORIGINS` in the env examples allows ports 5173 and 5174, but the Next.js dev server uses 3000. The client cannot call the API from a browser until this is changed.
- The compose and test database image is `postgis/postgis:16-3.4`, which does not ship pgvector. Tasks 1.3 and 2.2 must change it in both places (`api/docker-compose.yml`, `api/tests/utils/db.py`).
- Roles in code are `ADMIN` and `CUSTOMER`; the scope breakdown calls the second one "client".
- `/api/v1/health` returns a static `ok`; task 1.5 asks for dependency checks.
- `api/README.md` links to documents under `api/docs/`, an `api/CLAUDE.md` and a CI setup from the starter kit that were not copied here.
- Email and SMS jobs exist in `app/workers/`; whether they are kept is task 1.1.
