# RAG-8.1 — verification (2026-12-30, Apple silicon, Docker 29.6.2, arm64)

## Gates
- `uv --directory api run ruff check .`: All checks passed. `ruff format --check .`: 519 files formatted. `mypy`: no issues in 515 source files.
- `uv --directory api run pytest -m "not db and not redis"`: 2489 passed, 596 deselected (includes the two tests of `test_dockerfile_targets.py`).
- `pnpm --dir client lint` and `tsc --noEmit`: no output (clean). `pnpm --dir client test`: 135 pass, 0 fail. `pnpm --dir client build`: succeeds, `client/.next/standalone/server.js` exists.

## API image (`docker build --platform linux/arm64 --target production -t rag-api:prod api`)
- AC1: `docker image inspect`: `arm64`, user `app`, env `APP_ENV=production`. In the image `which pytest ruff mypy` prints nothing, `import pytest` gives `ModuleNotFoundError`, `ls tests` fails.
- AC3: on a disposable pgvector container with `APP_ENV` unset and throwaway JWT secrets, the migrate-and-seed command exits 0 (`seed init.roles: done`); `psql`: 2 rows in `AccountRole`, 0 in `Account`.
- Edge case: the same image without the JWT secrets exits 1: `Value error, production: jwt_secret must be set; jwt_refresh_token_secret must be set`.
- AC2: run with `-e` variables only against that database, published on 127.0.0.1:3101: `GET /api/v1/health/live` gives `200 {"status":"ok"}`; `docker stop` takes 0.78 s.

## Client image (`docker build --platform linux/arm64 -f client/Dockerfile.production -t rag-client:prod client`, no `API_URL` build argument)
- AC4: `arm64`, user `node`. `/app` holds `.next`, `node_modules`, `package.json`, `public`, `server.js`; no `.env*`, no `.ts`/`.tsx` outside `node_modules`, and no `typescript`, `eslint` or `tailwindcss` package. The only directories named `typescript` are Next's own `dist/lib/typescript` and `dist/server/typescript`.
- Edge case and AC5, run with no `API_URL`: the server starts; `GET /` is `307` to `/sign-in`; a `/_next/static/chunks/*.css` file is `200`; `docker stop` returns in under 1 s.
- AC5, API reached from the container: with a token from `POST /api/v1/auth/sign-in` (seeded admin) as the `rag_access` cookie, `GET /` on the image run with `API_URL=http://host.docker.internal:3001` is 200 and shows "New chat" (2) and "Documents" (1). The same image with `API_URL=http://host.docker.internal:3999` is 200 and shows neither: the value is read at run time, not baked in.
- AC6: `docker compose up -d --build` builds the development images; all services Up, `GET :3001/api/v1/health/live` is 200 and `GET :3000/sign-in` is 200.

## Not verified
- Anything on AWS: no ECR push, no Fargate run, no amd64 build of these files.
- A browser sign-in through the `/sign-in` form on the new client image (the token was obtained from the API and given as the cookie).
- The worker and the two consumers run from the API image (`--consume-documents` also needs the corpus mounted, see the RUNBOOK).
- Image sizes.
