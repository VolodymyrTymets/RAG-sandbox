# RAG-8.1 — Production images (API and Next.js, linux/arm64)

## Problem
The repo builds only development images: the API image's `development` target adds the `dev` group and the tests, and `client/Dockerfile` runs `next dev` with the source mounted (ADR-106). Nothing can run on ECS Fargate (ARM64), the Phase 8 target. The ticket row: "API without dev dependencies or dev seeds; Next.js production build (`output: "standalone"`); both built for `linux/arm64`"; done when "both images start with `docker run` from environment variables alone".

## Goal / business value
Delivery of Phase 8, the AWS learning stand (goal 1). It changes no search code, so no eval score moves (P2). Every service stays local at runtime (P1): nothing here calls a cloud service.

## Scope
- in: a `production` target in `api/Dockerfile` (no `dev` group, no tests, `APP_ENV=production` baked in as the default so no dev seed can run); `client/Dockerfile.production` building `output: "standalone"` and running `node server.js` as the non-root `node` user; `output: "standalone"` in `client/next.config.ts`; the build and `docker run` commands in `docs/RUNBOOK.md`; a unit test that pins the API image's shape.
- **out (explicit):** ECR, Terraform, CI that builds or pushes (T4, tickets 8.x); Bedrock, SQS, S3 or any setting that switches providers; changing `docker-compose.yml` or the development images; a healthcheck instruction; TLS and the `secure` cookie behind a load balancer; image size tuning; multi-arch manifests (arm64 only); an admin account for production (production seeds only the roles, ADR-147).

## Acceptance criteria
- [x] AC1 Given `docker build --platform linux/arm64 --target production api`, then `docker image inspect` says `arm64`, and the image holds no pytest, ruff or mypy and no `tests/` folder.
- [x] AC2 Given the API image run with `DATABASE_URL`, two distinct 32+ character JWT secrets and a reachable Postgres, when `GET /api/v1/health/live` is called, then 200.
- [x] AC3 Given the same image with `APP_ENV` unset, then `python -m app.seeds` would run `InitRoles` only (the sample admin and clients are not made).
- [x] AC4 Given `docker build --platform linux/arm64 -f client/Dockerfile.production client`, then the image is `arm64`, holds no `node_modules` dev packages and no source, and runs as `node`.
- [x] AC5 Given the client image run with `API_URL`, when `GET /` is called, then the sign-in redirect (a response, not a crash), and `docker stop` ends it promptly.
- [x] AC6 `pnpm --dir client build`, lint, typecheck and test pass with the new config; `docker compose up -d --build` still builds the development images unchanged.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| Production image run without `JWT_*` secrets | the app refuses to start and names the fields, never the values (existing validator) | `config.py` |
| Client run without `API_URL` | a page that needs the API fails with the existing "API_URL is not set" error; the server still starts | `client/lib/api.ts` |
| Secrets or `.env` files in the build context | excluded by the existing `.dockerignore` files (A6) | repo |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | "Without dev seeds": drop the code or gate it? | Gate it: the image bakes `APP_ENV=production`, and `seed_items` already returns only `InitRoles` there. The dev seed code stays in the image, as it is part of `app/`. | Yes, if the code must be absent |
| 2 | One API image for the worker and consumers too? | Yes, the same image with another command (the `worker` target is already `--no-dev`); no new worker target. | No |
| 3 | A separate `client/Dockerfile.production` or a target in `client/Dockerfile`? | Separate file: `docker-compose.yml` builds `client/Dockerfile` without a target, so a new last stage would change the dev stack. | No |
