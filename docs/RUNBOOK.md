# Runbook

> How to run this project, and what goes wrong. Commands run from the repo root.

## First run
Prerequisites: uv (fetches Python 3.14), Node 24 with pnpm 12.4.2, Docker.

```bash
uv --directory api sync
pnpm --dir client install --frozen-lockfile
cp api/.env.development.example api/.env.development
# set JWT_SECRET and JWT_REFRESH_TOKEN_SECRET to two different 32+ character values, e.g. `openssl rand -hex 32`
docker compose --project-directory api up -d --build
curl localhost:3001/api/v1/health      # {"status":"ok"}
pnpm --dir client dev                  # http://localhost:3000
```

Stop with `docker compose --project-directory api down`. Adding `-v` deletes the database.

## Commands
See the command map in `CLAUDE.md`. The full backend suite is `uv --directory api run pytest` (needs Docker, about 2 minutes). The client has no tests yet.

## Undocumented steps
- After a route or schema change: `uv --directory api run python -m app.cli --export-openapi` (a unit test fails on a stale file).

## Common failures
| Symptom | Cause | Fix |
|---------|-------|-----|
| API container exits: `jwt_secret must be at least 32 characters` | placeholder secrets in the development env file | set both secrets |
| `port is already allocated` | another Postgres, Redis or stack on 5432, 6379 or 3001 | `api/set-ports.sh <BASE_PORT>`, or set `EXPOSE_API_PORT`, `EXPOSE_POSTGRES_PORT`, `EXPOSE_REDIS_PORT` |
| Browser blocks API calls from the client (CORS) | `CORS_ORIGINS` lists 5173 and 5174 | add `http://localhost:3000` |

## Release
None. Deployment is out of scope.
