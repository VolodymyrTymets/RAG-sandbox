# ADR-155 — Build a production image for the API and one for the client, for linux/arm64

- **Date:** 2026-12-30
- **Status:** accepted
- **Deciders:** maintainer (approved with the plan of RAG-8.1)
- **Ticket:** RAG-8.1
- **Supersedes:** the row "A production build of the client in the image" of ADR-106

## Context
Phase 8 of the scope breakdown has the same code run locally and in AWS (ECS Fargate, ARM64). Only development images existed: the API's `development` target adds the dev group and the tests, and the client image runs `next dev` with the source mounted. ADR-106 rejected a production client build because "there is no production". `docs/BUSINESS_MODEL.md` listed production deployment as out of scope, and `docs/ARCHITECTURE.md` named no production environment.

## Decision
- Phase 8 is in scope for building images; nothing is deployed and no cloud service is called by this ticket (P1 holds, C5 is untouched).
- **API:** a `production` target in `api/Dockerfile`, on the same `base` as the worker (no dev group, no tests). It bakes in `APP_ENV=production`, so a bare `docker run` makes no sample users (the seeds registry) and the settings refuse weak or missing JWT secrets. `CMD ["api"]`; the worker and the consumers are the same image with another command (not run from it in RAG-8.1; `--consume-documents` also needs the corpus folder mounted, since the image holds none, ADR-114).
- **Client:** `output: "standalone"` in `client/next.config.ts` and a separate `client/Dockerfile.production` (build stage with pnpm, runner stage with only `.next/standalone`, `.next/static` and `public`, user `node`). It is started with `node server.js`: `next start` is unsupported with this output and logs a warning. `API_URL` is read when a request needs the API, so one image takes any API address.
- **Architecture:** chosen by `docker build --platform linux/arm64`, not written in a `FROM`, so the same files still build on an amd64 runner.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| A new last stage in `client/Dockerfile` | `docker-compose.yml` builds that file without a target; the dev stack would start building the production stage |
| Removing the dev seed code from the image | `app/` is one package and the registry already gates it by `APP_ENV`; a pinned test (`test_production_gets_the_roles_only`) holds that |
| A `HEALTHCHECK`, TLS, an ECR push | later Phase 8 tickets |

## Consequences
- Positive: both images start from environment variables alone (measured in `docs/features/RAG-8.1/verification.md`).
- Accepted cost: a bare `docker build api` now ends at `production` (the last stage); `docker-compose.yml` names its targets, so it is unchanged.
- The `secure` flag of the session cookies follows `NODE_ENV=production`: over plain http on a host other than localhost a browser keeps no session. TLS comes with the load balancer.
- No eval score moves (P2): no search or prompt code changed.
