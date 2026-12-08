# RAG-2.4 — Migrations (Alembic)

## Problem
The scope breakdown lists 2.4 "Migrations (Alembic)", done when "Empty database migrates up and down cleanly".
Earlier tickets (1.3, 2.1, 2.2, 2.3) already built the Alembic environment and three revisions, with tests, so the
ticket has no work left of its own. This spec records that, so 2.4 can be closed on evidence and not left open.

## Goal / business value
Ranked goal 3 (delivery speed): do not rebuild what exists. Goal 2 is served because 2.2/2.3 and every later schema
change depend on a migration path that is proven to go up, down and up again.

## Scope
- in: map each part of the done-criterion to the test that proves it; run those tests and record the output; add this
  spec and `plan.md`.
- **out (explicit):** any change to `api/`, to a revision (`0001` to `0003` are frozen), to a test, or to CI; a
  migrate/rollback CLI; documenting migration commands in the RUNBOOK; a single-head test; the stale `2.4` comments in
  `env.py` and the models (a comment sweep is a separate `chore`, rule C1). Updating the status in the scope doc is the
  maintainer's.

## Acceptance criteria
- [x] AC1 Given an empty Postgres, when `upgrade head` runs, then the schema equals what the models declare
      (`test_upgrade_builds_exactly_the_objects_the_models_declare`) and `alembic check` is clean
      (`test_check_reports_no_difference_between_the_revision_and_the_models`).
- [x] AC2 Given the database at head, when it downgrades to `base`, then no application object remains and `vector`
      stays (`test_downgrade_removes_every_application_object_and_keeps_vector`).
- [x] AC3 Given a downgraded database, when it upgrades again, then the schema and `alembic check` are as in AC1
      (`test_the_schema_can_be_built_again_after_a_downgrade`).
- [x] AC4 The API container migrates a fresh database on boot (`api/docker-entrypoint.sh`; `test_the_development_image_serves_health_after_it_migrated` in `api/tests/e2e/test_docker_image.py`).
- [x] AC5 `ruff check`, `ruff format --check`, `mypy`, unit, db and e2e all pass, run in this PR.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| Intermediate steps (down to `0002`, `0001`) | Covered by the RAG-2.2 and RAG-2.3 tests with rows kept | existing tests |
| Docker not running | db and e2e checks cannot run; they go under "Not verified" and the ticket is not called done | rule B1 |
| A gap found while running the tests | Stop and report (rule B4); do not widen this PR | rule C1 |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Close 2.4 as already done, or add gap-fillers | Close as done, no code | answered by the maintainer |
| 2 | Does a docs-only PR need a branch and a draft PR | Yes, `chore/RAG-2.4-close-migrations`, draft (rules A1, A4) | No |
