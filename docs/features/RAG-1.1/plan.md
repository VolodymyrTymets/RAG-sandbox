# RAG-1.1 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr - 2026-04-12

**PR split (maintainer's choice, edit before signing):** one draft PR. The other option is two PRs: R1 to R3,
then R4 to R7.

Signing also approves: (a) deleting the tests of removed features and the assertions about removed tables,
routes and settings (B3); (b) one `# noqa: S105` / `S106` with `# WHY:` where the fixed development password
is defined (S3, B3); (c) removing the `sentry-sdk` dependency.

Pattern followed: `api/app/seeds/items/init_admin.py`, `api/migrations/versions/0002_seed_history.py`,
`api/docker-compose.yml`, `api/set-ports.sh` and their tests. Branch: `feat/RAG-1.1-trim-api-root-stack`.

## Contract changes
- REST, **breaking**: `/auth/otp/request`, `/auth/otp/verify`, `/auth/sign-up`, `/auth/password/restore` and
  `/auth/password/reset` are removed, with error code `INVALID_RESET_TOKEN`. No consumer: the client is a scaffold.
- data: new revision `0003` drops `Notification`, `NotificationRecipient`, `DeletedHistory` and the
  `AccountIdentity` OTP and reset columns with their index. Downgrade recreates them empty: dropped data is not
  recovered (local sample data only). Revisions `0001` and `0002` are not edited.
- developer commands: compose and both scripts move to the root; `set-ports.sh <BASE>` now means the client port
  (client BASE, API +1, Postgres +2, Redis +3). Default CORS origin becomes `http://localhost:3000`.
- compose project name changes from `api` to the directory name, so volumes are new; old ones are kept.
- generated output: `api/openapi.json` via `uv --directory api run python -m app.cli --export-openapi`.

## Requirements (ordered, each independently verifiable, one commit each)

**Databases used for checks (all requirements):** the old compose project `api` and its volume are never started
again; the maintainer decides what happens to them. Every run uses a throwaway project,
`docker compose -p rag11-<requirement> up -d --build`, so each starts on an empty database and the default
project stays unused. Stop with `down` (no `-v`); removing throwaway volumes needs confirmation (C4). The new
revision therefore never reaches existing data during this work.

### R1 — Keep/drop list (S)
- files: `docs/features/RAG-1.1/module-review.md` (new)
- test: none. executed how: every module under `api/app/` matched to a row, "unused" claims checked by search

### R2 — Compose at the root, with the client (M)
- files: `docker-compose.yml` (from `api/`; contexts `./api`, `./client`; env file `api/.env.development`; `client`
  on `127.0.0.1:${EXPOSE_CLIENT_PORT:-3000}:3000`, source mounted, `node_modules` and `.next` in volumes),
  `client/Dockerfile`, `client/.dockerignore` (new; Node 24, pnpm 12.4.2, frozen lockfile, non-root, dev server),
  `.gitignore` (add `.env`), the compose header comment (no more OTP codes in responses once R5 lands)
- test: `tests/e2e/test_docker_image.py` stays green
- first: read the Next.js guides in `client/node_modules/next/dist/docs/` for local development and self-hosting,
  and check the Node 24 / pnpm image setup with Context7; set polling only if the mount needs it
- executed how: after the maintainer confirms, `docker compose -p api down` (no `-v`); then
  `docker compose -p rag11-r2 up -d --build`; curl health, screenshot the client, edit and revert `client/app/page.tsx`,
  `docker stats --no-stream`, with the numbers recorded in
  ADR-106 and the PR body (P4)
- risk: file watching through a macOS mount; memory

### R3 — Scripts at the root, CORS for the client (M)
- files: `set-ports.sh`, `move-env.sh` (moved). `set-ports.sh` writes root `.env` (`EXPOSE_*`), `api/.env` (`PORT`,
  `REDIS_PORT`, `DATABASE_URL` port, `CORS_ORIGINS`) and `CORS_ORIGINS` in `api/.env.development` only if present;
  `app/config.py`, env examples
- test: `test_set_ports_script.py`, `test_move_env_script.py`, `test_config.py`, `test_cors_origins.py`,
  `test_http_security_headers.py`
- executed how: the agent adds a `git worktree`. The **maintainer** (the agent never writes env files) runs
  `./move-env.sh <worktree>` from this checkout, then `./set-ports.sh 4000` in the worktree and `./set-ports.sh 3000`
  here. The agent lists the copied file names only (`ls -a`, no contents), shows with `docker compose config` that each
  directory gets its own default project name, starts both stacks as `-p rag11-r3a` and `-p rag11-r3b`, curls both,
  sends CORS preflights from 3000 and 4000, and stops them with `down`. Removing volumes or the worktree needs
  confirmation (C4). Whatever the maintainer does not run goes under "Not verified"

### R4 — Seeded users sign in with a password (M)
- files: `app/seeds/items/init_admin.py`, `init_customer.py` (find by email, create a password identity with the
  Argon2 hash of one shared development password; phone samples removed), `app/services/account.py`
- test: `tests/integration/db/test_db_seed_init_*.py`; a sign-in over HTTP after seeding, wrong password 401
- executed how: empty database (`-p rag11-r4`), `curl` `/auth/sign-in` for admin and a client, and with a wrong password
- risk: the repo is public; the password protects local sample data only

### R5 — Remove OTP, sign-up, restore, reset, notifier, email and SMS (L)
- files: `routers/auth.py`, `routers/notifier.py`, `schemas/notifier.py` (delete), `core/queue.py` (comments), `main.py`, `dependencies.py`, `schemas/auth.py`,
  `services/{otp,notifier}.py` (delete), `services/{password_auth,tokens,account}.py`, `workers/{email,sms}.py`
  (delete), `worker.py`, `core/errors.py`, `openapi.json` (regenerated)
- test: delete the tests of removed features; `tests/utils/auth.py` creates its accounts through
  `AccountService` instead of calling sign-up; removed routes answer 404
- executed how: running API: removed routes 404; sign-in, refresh, password change, sign-out still work; worker starts;
  `git grep -niE "otp|notifi|send_totp|password_reset|restore" -- api/app api/openapi.json` returns nothing
- risk: many tests depend on the sign-up helper

### R6 — Drop unused tables and columns (M)
- files: `migrations/versions/0003_drop_unused.py` (new), `models/{notification,system,account,__init__}.py`
- test: `test_db_migrations.py` (upgrade, check, downgrade), model tests updated
- executed how: `alembic upgrade head`, `downgrade -1`, `upgrade head` on a throwaway stack (`-p rag11-r6`); list tables

### R7 — Remove Sentry (S)
- files: `core/sentry.py` (delete), `main.py`, `config.py`, `cli.py`, `core/logging.py` (only what Sentry alone used),
  `pyproject.toml` and `uv.lock` via `uv --directory api remove sentry-sdk`, env examples
- test: delete `test_sentry.py`; `test_config.py` updated
- executed how: API boots; health answers; `git grep -ni sentry -- api/app api/pyproject.toml` returns nothing

## Docs to update in this PR
- [x] spec.md checked off; ADR-106 (root compose, dev-server client); ADR-107 (password sign-in only, starter
  modules removed; supersedes the OTP part of ADR-103)
- [x] CLAUDE.md dev-server row; README.md, api/README.md, client/README.md, docs/RUNBOOK.md (commands, ports,
  seeded logins, database reset, `EXPOSE_HOST` warning, `COMPOSE_PROJECT_NAME`, old `api` volume)
- [x] docs/ARCHITECTURE.md (layout, sign-in and boot flows, Sentry row, landmines); docs/DOMAIN_GLOSSARY.md (Identity)

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| removal breaks tests of kept features | R5 takes longer | run the full suite after each of R5 to R7 |
| client container is heavy | later services do not fit | `docker stats` in R2 |
| the whole ticket is more than a day (F2) | large review | one commit per requirement; can split after R3 |

## Assumptions
- A lint suppression is needed only if ruff flags the constant; the password meets the existing new-password rules.
- No new runtime dependency. Client commands outside Docker: `pnpm --dir client dev --port <BASE>`.
