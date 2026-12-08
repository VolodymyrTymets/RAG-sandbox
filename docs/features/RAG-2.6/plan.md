# RAG-2.6 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr - 2026-12-08

Pattern followed: `docs/features/RAG-2.5/` (spec + plan, evidence in the PR body). No code is written, so there is no
code precedent to follow and no new pattern, so no ADR.
Branch: `chore/RAG-2.6-close-sign-in`.

## Contract changes
- boundary: none. `POST /api/v1/auth/sign-in` is unchanged, so `api/openapi.json` is not regenerated.
- data: none.
- generated output: none.

## Requirements (ordered, each independently verifiable)

### R1 — Prove the done-criterion with the tests (S)
- files: none changed. Read-only: `api/app/routers/auth.py`, `api/tests/integration/http/test_http_seeded_sign_in.py`,
  `api/tests/integration/http/test_http_auth_sign_in.py`.
- layer: none (verification only).
- test: the existing tests named in spec AC1 to AC3, unchanged.
- executed how: `uv --directory api run pytest tests/integration/http/test_http_seeded_sign_in.py
  tests/integration/http/test_http_auth_sign_in.py` (needs Docker for the database); output goes into the PR body.
- risk: Docker is not running, or a test is red on `main`. If red, stop and report (B4); if no Docker, list under
  "Not verified" and do not claim done (B1).

### R2 — Call the endpoint on a running stack (S)
- files: none changed. Needs `api/.env.development` (see RUNBOOK); it is read, never printed or committed (A6).
- layer: none (execution only).
- test: none new; AC4 is the live call.
- executed how: first `docker ps` and `docker volume ls --filter name=rag26` (nothing of `rag26` exists; note what
  the maintainer's stack publishes). Start a separate compose project with every host port moved and without Kafka
  (sign-in does not need it, and it saves memory, P4):
  `EXPOSE_POSTGRES_PORT=5433 EXPOSE_REDIS_PORT=6380 EXPOSE_API_PORT=4001 docker compose -p rag26 up -d --build db redis api`.
  Memory cost (P4): one more Postgres, Redis and API container next to the maintainer's stack, a few hundred MB in
  total, no model and no Kafka; it runs alongside, and the maintainer accepts this at approval, else stops their stack
  first. `/api/v1/health` will report Kafka (and maybe Ollama) down; that is expected. Then `curl -s -X POST
  localhost:4001/api/v1/auth/sign-in` as `admin+d1@example.com` and `client+d1@example.com` with the development
  password (200 and tokens), and once with a wrong password (401). Record request and response with the tokens cut
  to their first 8 characters (D8). Stop with `docker compose -p rag26 down -v`, which deletes only that project's
  volumes; it is a destructive command, so it runs only after the maintainer confirms it in the same message (C4).
- risk: the stack does not start here (Ollama on the host is needed for the health check, not for sign-in); if it
  fails twice, stop and report (F2) and list AC4 under "Not verified".

### R3 — Record it (S)
- files: `docs/features/RAG-2.6/spec.md` (tick AC1 to AC5 with the observed results), `docs/features/RAG-2.6/plan.md`
  (this file; the signature is the maintainer's).
- layer: docs.
- commit: stage only the two named files (`git add docs/features/RAG-2.6/spec.md docs/features/RAG-2.6/plan.md`),
  never `-A` or `.`: the untracked `dump.rdb` and `.serena/` must not reach the public repo (A6).
- test: none; check is that each ticked AC names a test or a recorded call that ran.
- executed how: not applicable; read against the R1 and R2 output.
- risk: none.

## Verification and evidence
- Commands, each with its real output in the PR body: `uv --directory api run ruff check .`,
  `uv --directory api run ruff format --check .`, `uv --directory api run mypy`,
  `uv --directory api run pytest -m "not db and not redis"`, `uv --directory api run pytest -m db` and
  `uv --directory api run pytest -m e2e`.
- Not verified, stated in the PR: the maintainer's persistent dev volume; any client login page (out of scope); the
  scope doc status (the maintainer sets 2.6 to Done there).

## Docs to update in this PR
- [x] docs/features/RAG-2.6/spec.md (acceptance criteria)
- [ ] docs/ARCHITECTURE.md, docs/DOMAIN_GLOSSARY.md, ADR: not needed, nothing structural or new (key flow 1 already
      describes sign-in).

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| The live stack touches the maintainer's running stack (ports, volume) | data loss or a port clash | separate project name and ports; `docker ps` and `docker volume ls` before R2 |
| `down -v` is destructive | wrong volumes removed | scope it with `-p rag26`, show `docker volume ls --filter name=rag26` first, run only after confirmation (C4) |
| "Session/token" in the ticket means a browser session or a client page, not a JSON token pair | 2.6 closes with a gap | the maintainer reads spec AC1 to AC4 at approval; a gap becomes its own ticket |

## Assumptions
- 2.6 is closed as already done, as 2.4 and 2.5 were (the maintainer confirms or changes this at approval).
- Method is email and password (ADR-107).
- Complexity: R1 S, R2 S, R3 S. One PR, one requirement, opened as a draft.
