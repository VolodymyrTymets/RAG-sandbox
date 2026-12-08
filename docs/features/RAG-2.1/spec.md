# RAG-2.1 — Schema: users and roles (admin, client)

## Problem
The scope breakdown calls the two roles "admin" and "client". The schema (inherited from the starter kit) already has
`Account`, `AccountRole`, `AccountOnRole` with the role type enum `AccountRoleType`, but the second value is
`CUSTOMER`. Code, seeds, docs and the scope doc use two words for one role (`docs/ARCHITECTURE.md` lists it as a
landmine).

## Goal / business value
Ranked goal 1 (learn and practise RAG): one vocabulary across the schema, the code and the docs, before 2.2 to 2.6 and
Phase 4 build on it. The non-negotiables P1 to P4 are untouched.

## Scope
- in: rename the enum value `CUSTOMER` to `CLIENT` (Postgres enum type, Python enum, every use in `api/app`,
  tests, seeds and docs); rename the sample-account seed item and its emails to match; edit `0001_init` in place
  (decided by the maintainer); glossary, architecture landmine and an ADR.
- **out (explicit):** a `role` column on `Account` and dropping `AccountRole`/`AccountOnRole`/`lastAccountRoleId`
  (the maintainer chose to keep the tables); any new table (2.2, 2.3); new routes or auth changes; the `client/` app
  (it has no role code); a squash or a second Alembic revision; wiping anyone's local database (maintainer step).

## Acceptance criteria
- [ ] AC1 Given an empty Postgres, when the migrations run to head, then `AccountRole.type` is the enum
      `AccountRoleType` with values `ADMIN` and `CLIENT`, and `Account`, `AccountRole`, `AccountOnRole` exist.
- [ ] AC2 Given that database, when the migrations step down to base and up to head again, then both succeed.
- [ ] AC3 Given the dev seeds, when they run, then roles `ADMIN` and `CLIENT` exist, `admin+d1@example.com` and
      `client+d1@example.com` to `client+d3@example.com` can sign in, and a second seed run adds nothing.
- [ ] AC4 Given an account with the `CLIENT` role, when it calls a route guarded by `ADMIN` or `CLIENT`, then 200;
      a token with neither role is refused as before.
- [ ] AC5 A case-insensitive substring search for `customer` in `api/app`, `api/tests`, `api/migrations`, `docs`
      and both READMEs finds only these allowed hits: `PydanticCustomError`; files under `docs/features/` (finished
      plans and this spec describe the rename); `docs/decisions/ADR-111*` and the status line of `ADR-109`.
- [ ] AC6 All checks of the command map pass for `api/`.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| Existing local database built from the old `0001_init` | Not migrated: it must be reset (`docker compose down -v`); the agent never runs this | maintainer (edit in place) |
| `SeedHistory` rows named `init.customer` in an old database | Irrelevant after the reset; stated in the PR | assumption |
| API consumers sending `CUSTOMER` | None exist: `openapi.json` has no occurrence and `client/` has no role code | checked in the repo |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Rename the seed file, class, item name and emails too? | Yes (`init_client`, `InitClient`, `init.client`, `client+dN@`), one vocabulary | Yes, at approval |
| 2 | Enum value spelling | `CLIENT`, same upper-case style as `ADMIN` | No |
