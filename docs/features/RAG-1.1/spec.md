# RAG-1.1 — Review the backend API, remove unused modules, run app and client as one stack

## Problem
The backend is starter-kit code with features the RAG project does not need. The stack is started from `api/`,
so the web client cannot run in it, and the port script knows nothing about the client.

## Goal / business value
Delivery speed (goal 3): less unused code, and two tasks can run side by side. P1 (local only): Sentry goes.
P4 (16 GB) applies to the new client container.

## Source
Scope breakdown, task 1.1, with the maintainer's notes (Docker at the root, `set-ports.sh` for the client:
3000 for one workspace, 4000 for another; reference `VolodymyrTymets/POC-base`).

## Decided by the maintainer (2026-12-04)
1. The list **and** the removal are in this ticket.
2. The client runs as a dev server only. This project has no production.
3. The keep/drop table is right.
4. The seeded users get a **fixed development password** written in the code.

## Scope
- in: the keep/drop list; removal of the dropped modules with their tables, tests and settings; password
  sign-in for the seeded users; compose at the root with a client; `set-ports.sh` and `move-env.sh` at the
  root; CORS for the client's port; docs.
- **out (explicit):** PostGIS (1.3); pgvector, Kafka, Ollama (1.3); dependency health checks (1.5); client calls
  to the API (4.1); the `files` module (decided in Phase 7); `phoneNumber` and `isPhoneVerified` on the profile;
  CI changes.

## Keep/drop list (approved)
| Module | Verdict |
|--------|---------|
| `core/` except Sentry | keep |
| Password sign-in, refresh, sign-out, password change, JWT | keep |
| OTP request and verify | drop |
| Sign-up | drop |
| Password restore and reset | drop |
| `account`, `account_role`, `account_profile` | keep |
| `files` | keep until Phase 7 |
| `notifier`, email and SMS workers | drop |
| arq worker, queue, `ping`, Redis | keep |
| `Notification`, `NotificationRecipient`, `DeletedHistory` | drop |
| `seeds/`, `SeedHistory` | keep |
| Sentry | drop |
| PostGIS | drop in 1.3 |

## Acceptance criteria
- [x] AC1 The keep/drop list is in the repo and covers every module under `api/app/`.
- [ ] AC2 The dropped routes answer 404 and are absent from `openapi.json`; no dropped module, setting or
  dependency remains in `api/app/`.
- [x] AC3 On a fresh database the seeded admin and the three seeded clients sign in with the development password;
  a wrong password gets 401.
- [x] AC4 Migrations upgrade and downgrade cleanly; after upgrade the dropped tables and columns are gone.
- [ ] AC5 From the repo root, `docker compose up -d --build` starts db, redis, api, worker and client; the API
  health route and the client page both answer; an edit to a client file shows without a rebuild.
- [ ] AC6 `./set-ports.sh 3000` gives client 3000, API 3001, Postgres 3002, Redis 3003; `4000` gives 4000 to 4003.
- [ ] AC7 Two checkouts in differently named directories run at once without port, container or volume clashes.
- [ ] AC8 The API's CORS settings allow the client's origin for either base port.
- [ ] AC9 `./move-env.sh <dir>` copies the root and `api/` env files into another checkout.

AC2 is not ticked: the dropped routes and modules are gone, but the `phonenumbers` dependency and the `PhoneNumber`
type that only OTP used are still there. Removing them needs the maintainer's approval.

AC5 to AC9 are not ticked: they are covered by tests or by runs under throwaway compose project names, not yet by a
run with default project names in two real checkouts. See "Not verified" in the pull request.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| database seeded before this change | seeded users keep no password; reset the database (documented) | assumption |
| old `api_pgdata` volume | not reused, not deleted | assumption |
| `APP_ENV=production` | no sample users, so the development password is never created | existing registry |
| `EXPOSE_HOST=0.0.0.0` | users with a public password are reachable from the network; documented warning | assumption |
| bad or missing base port | usage message, nothing written | existing behaviour |
| `api/.env.development` missing | the script does not create it | existing behaviour |
| two checkouts with the same directory name | set `COMPOSE_PROJECT_NAME` (documented) | assumption |

## Open questions
None.
