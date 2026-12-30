# ADR-106 — Run the whole development stack with one compose file at the repo root

- **Date:** 2026-12-04
- **Status:** accepted; the row "A production build of the client in the image" is superseded by ADR-155 (RAG-8.1)
- **Deciders:** maintainer
- **Ticket:** RAG-1.1

## Context
The compose file lived in `api/`, so the web client could not run in the same stack, and two checkouts could not run side by side without editing ports by hand. The project has no production.

## Decision
`docker-compose.yml` at the repo root runs db, redis, api, worker and client. The client container runs the Next.js dev server only, with the source mounted and `node_modules` and `.next` in volumes. `set-ports.sh <BASE>` gives client BASE, API BASE+1, Postgres BASE+2, Redis BASE+3. The compose project is named after the checkout directory.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| A production build of the client in the image | there is no production, and it would lose live reload |
| Client on the host only | the maintainer asked for one stack |

## Consequences
- Positive: one command starts everything; two checkouts can run at once with different base ports.
- Accepted cost: memory. Measured idle with `docker stats` on 2026-12-04: client 422 MiB, api 84 MiB, db 71 MiB, worker 40 MiB, redis 9 MiB, about 630 MiB in all. The Docker VM on this machine is limited to 7.75 GiB, which matters when Ollama arrives.
- Accepted cost: volumes of the old `api` compose project are not reused.
- Follow-ups: after a client lockfile change, run `docker compose up -d --build --renew-anon-volumes`.

## Revisit when
The 16 GB budget gets tight: the client can then run on the host.
