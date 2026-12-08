# RAG-2.1 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr - 2026-12-08

Signing also approves: (a) editing the applied revision `api/migrations/versions/0001_init.py` in place, which breaks
existing local databases until the maintainer resets them; (b) the seed login emails changing from `customer+dN@` to
`client+dN@`; (c) **overriding ADR-109's "one-time exception" clause**: ADR-109 says every schema change after the
squash is a new revision, and this plan edits the init revision again instead (maintainer's choice in the planning
round; it is recorded on disk by ADR-111, below).

Pattern followed: the role code in `api/app/models/account_role.py` and the init revision in
`api/migrations/versions/0001_init.py`. **Departure:** ADR-109 allowed editing the init revision once; this is a
second time, so ADR-111 amends ADR-109. The ADR-conforming alternative is a revision `0002` with
`ALTER TYPE "AccountRoleType" RENAME VALUE 'CUSTOMER' TO 'CLIENT'` (safe for existing databases, no reset); the
maintainer declined it.
Branch: `feat/RAG-2.1-role-client`.

## Contract changes
- data: Postgres enum `AccountRoleType` becomes `('CLIENT', 'ADMIN')`. No row migration: the init revision is edited
  and existing local databases are reset by the maintainer (`docker compose down -v`; the agent never runs it, C4).
- boundary: none visible. `api/openapi.json` has no role enum today; regenerated to prove it.
- seeds: item name `init.customer` becomes `init.client`; sample emails become `client+d1@` to `client+d3@`.

## Requirements (ordered, one commit each)

### R1 — Rename the role to CLIENT in schema, code and tests (M)
- files: `api/app/models/account_role.py` (enum member, docstring task label), `api/migrations/versions/0001_init.py`
  (both enum literals, lines 36 and 77), `api/app/routers/account_profile.py`, `api/app/routers/files.py`,
  `api/app/services/account.py` (docstring and the granted role), `api/app/seeds/items/init_admin.py` (comment), and
  every test naming `AccountRoleType.CUSTOMER`: `tests/unit/test_account_models.py`, `tests/integration/db/*`,
  `tests/integration/http/*`, `tests/utils/auth.py`, `tests/e2e/*`
- layer: model, migration, router, service, tests
- test: `tests/unit/test_account_models.py` and `tests/integration/db/test_db_account_models.py:187` (it reads
  `pg_enum` for `AccountRoleType` on real Postgres) are edited first to expect `ADMIN` and `CLIENT`; they fail on the
  old name, then pass: that is the failing-then-passing evidence. `tests/unit/test_initial_revision.py` stays
  unchanged as the guard that the migration labels and the Python enum agree
- executed how: `uv --directory api run pytest -m db` (fresh container: up, down, up again)
- risk: a missed `CUSTOMER` in a fixture; caught by the AC5 search and the full suite

### R2 — Rename the sample-account seed to client (S)
- files: `api/app/seeds/items/init_customer.py` becomes `init_client.py` via `git mv` (class `InitClient`, name
  `init.client`, emails `client+dN@example.com`; the constant `CUSTOMERS` becomes `CLIENTS` and the type
  `CustomerSample` becomes `ClientSample`, which `test_seed_assets.py` imports), `api/app/seeds/registry.py`, tests `test_seed_assets.py`,
  `test_seed_registry.py`, `test_db_seed_init_customer.py` becomes `test_db_seed_init_client.py`,
  `test_db_seed_registry_run.py`, `test_http_seeded_sign_in.py`, `e2e/test_db_seed_entrypoints.py`
- layer: seeds
- test: the renamed seed tests assert the new emails, a repeatable run, and sign-in as `client+d1@example.com`
- executed how: sign-in with seeded accounts is covered by `tests/integration/http/test_http_seeded_sign_in.py`
  under `pytest -m db` (app in process); seeding twice and the role rows by `pytest -m e2e` (Docker,
  `test_db_seed_entrypoints.py`). One real execution is added: an assertion in `tests/e2e/test_docker_image.py` that
  `POST /api/v1/auth/sign-in` as `client+d1@example.com` returns 200 against the container that test starts; the
  request and response are captured for the PR. If that proves impossible there, "client sign-in on a running app" goes
  under "Not verified". Resetting the maintainer's own dev stack is not done by the agent.
- risk: `DEV_SEED_PASSWORD` lives in `init_admin.py`; untouched

### R3 — Docs, ADR and generated output (S)
- files: `docs/DOMAIN_GLOSSARY.md` (identifier and enum table), `docs/ARCHITECTURE.md` (drop the "calls it client"
  landmine), `docs/RUNBOOK.md`, `README.md`, `api/README.md` (role and email names),
  `docs/decisions/ADR-111-role-client-and-init-revision.md` (new, amends ADR-109), `docs/decisions/ADR-109-pgvector-squash-and-kafka.md`
  (status line points at ADR-111), `docs/features/RAG-2.1/spec.md` (tick ACs),
  `api/openapi.json` (regenerated, no diff expected)
- layer: docs
- test: none for docs; the check is a plain case-insensitive substring search for `customer` over `api/app`,
  `api/tests`, `api/migrations`, `docs` and both READMEs. The allowed hits are exactly those listed in spec AC5:
  `PydanticCustomError`, `docs/features/**`, `docs/decisions/ADR-111*` and the ADR-109 status line. Any other hit
  fails the check; the full output goes in the PR
- executed how: `uv --directory api run python -m app.cli --export-openapi`, then `git diff --stat api/openapi.json`

## Verification and evidence
- Command map, run after each requirement and at the end: `uv --directory api run ruff check .`,
  `uv --directory api run ruff format --check .`, `uv --directory api run mypy`,
  `uv --directory api run pytest -m "not db and not redis"`, then `pytest -m db` and `pytest -m e2e`.
- AC4 is covered by `tests/integration/http/test_http_require_roles.py` (runs under `-m db`).
- Evidence: R1 the unit tests failing on the old name, then passing; R2 the e2e output including
  `tests/e2e/test_docker_image.py` and the seed entrypoint test; R3 the AC5 search output and the openapi diff.
- Not verified, and stated so in the PR: the dev stack via `docker compose up` against the edited migration
  (needs the maintainer's reset); the scope breakdown row, which the maintainer ticks.

## Docs to update in this PR
- [ ] docs/features/RAG-2.1/spec.md (acceptance criteria checked off)
- [ ] docs/RUNBOOK.md (line 29, seed emails), README.md (line 37), api/README.md (line 5)
- [ ] docs/decisions/ADR-109 (status line points at ADR-111)
- [ ] docs/ARCHITECTURE.md (landmine line removed)
- [ ] docs/DOMAIN_GLOSSARY.md (`CLIENT`)
- [ ] docs/decisions/ADR-111 (role naming; init revision edited in place a second time)
- [ ] Scope breakdown doc, row 2.1: marked Done by the maintainer

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| An existing local DB keeps the old enum and the API fails at boot | stack unusable until reset | the PR body says it first; `docker compose down -v` is a maintainer step |
| "Role column" in the doc was meant literally; only `AccountRole.type` fits it today | 2.1 done-criterion met indirectly | state it in the PR for the maintainer to confirm |
| A missed `CUSTOMER` breaks a route guard at runtime | 403 for clients | AC5 search plus the guard tests in `pytest -m db` |

## Assumptions
- Estimate: R1 M, R2 S, R3 S; under one day.
- No dependency added (C2), no `client/` change (no role code there), no new service or model (P4).
