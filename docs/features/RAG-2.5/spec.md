# RAG-2.5 — Seed admin and client users

## Problem
The scope breakdown lists 2.5 "Seed admin and client users", done when "Seed script is repeatable; both users
exist". Earlier work (RAG-1.1, ADR-107, RAG-2.1, ADR-111) already built the seed runner and the `init.roles`,
`init.admin` and `init.client` items, with tests on real Postgres. The ticket has no work left of its own. This spec
records that, so 2.5 can be closed on evidence, as 2.4 was.

## Goal / business value
Ranked goal 3 (delivery speed): do not rebuild what exists. The seeded admin and client are what sign-in (2.6) and
the later role checks depend on.

## Scope
- in: map each part of the done-criterion to the test that proves it; run those tests and record the output; add this
  spec and `plan.md`.
- **out (explicit):** any change to `api/`, to a seed item, to a test, or to CI; changing the sample emails, the
  development password or the number of sample clients; seeding production; docs of the seed commands (the RUNBOOK
  already lists the accounts); updating the status in the scope doc (the maintainer's).

## Acceptance criteria
- [x] AC1 Given an empty database in a development environment, when the seeds run, then the roles, one admin and
      three clients exist (`test_a_local_database_gets_two_roles_one_admin_and_three_clients`; the admin holds the
      admin role only, `test_the_admin_holds_the_admin_role_only`; each client holds the client role only,
      `test_each_client_has_the_sample_profile_and_the_client_role_only`).
- [x] AC2 Given a seeded database, when the seeds run again, then nothing is added and each item keeps one history row
      (`test_a_second_boot_adds_nothing`, `test_two_runs_create_one_admin_and_one_history_row`,
      `test_two_runs_add_nothing_and_leave_one_history_row`).
- [x] AC3 The seed also runs and exits 0 twice through its command, and the app boot seeds once
      (`test_the_command_seeds_and_exits_0_twice`,
      `test_starting_the_app_seeds_the_roles_and_a_second_start_adds_nothing`, in
      `api/tests/e2e/test_db_seed_entrypoints.py`).
- [x] AC4 Production gets the roles and no account (`test_production_gets_the_roles_and_no_account`).
- [x] AC5 `ruff check`, `ruff format --check`, `mypy`, unit, db and e2e all pass, run in this PR.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| A failing item | Stops the rest and is recorded (`test_the_first_failing_item_stops_the_rest`) | existing tests |
| Docker not running | db and e2e checks cannot run; they go under "Not verified" and the ticket is not called done | rule B1 |
| A gap found while running the tests | Stop and report (rule B4); do not widen this PR | rule C1 |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Close 2.5 as already done, or add gap-fillers | Close as done, no code, as for 2.4 | Yes, at approval |
| 2 | Does a docs-only PR need a branch and a draft PR | Yes, `chore/RAG-2.5-close-seeds`, draft (rules A1, A4) | No |
