# ADR-111 — Name the second role CLIENT and edit the init revision again

- **Date:** 2026-12-08
- **Status:** accepted
- **Deciders:** maintainer
- **Ticket:** RAG-2.1

## Context
The scope breakdown names the roles "admin" and "client". The schema inherited from the starter kit called the second one `CUSTOMER`, so the code, the seeds and the docs used two words for one role. The databases hold seeded samples only.

## Decision
- The enum `AccountRoleType` has the values `CLIENT` and `ADMIN`. The tables `AccountRole`, `AccountOnRole` and `Account.lastAccountRoleId` stay as they are.
- The rename is made in `0001_init` in place, not in a new revision. This amends ADR-109, which allowed the squash once and said every later schema change is a new revision. This is the second use of that exception.
- The sample-account seed item is `init.client`, with the emails `client+d1@example.com` to `client+d3@example.com`.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| A revision `0002` with `ALTER TYPE ... RENAME VALUE` | it follows ADR-109, but the maintainer preferred a clean history and has no data to keep |
| A `role` column on `Account` and dropping the role tables | a larger breaking change; the maintainer chose to keep the tables |
| Keep `CUSTOMER` and document the difference | two words for one role stays a landmine |

## Consequences
- Accepted cost: a database built from the old `0001_init` cannot start the API or seed. The maintainer resets it (the RUNBOOK section "Resetting the database"); the agent never runs that. The maintainer did it on 2026-12-08.
- Accepted cost: `init.customer` rows in an old `SeedHistory` table go with the reset.
- Follow-up: from the next schema change on (2.2), every change is a new revision again.

## Revisit when
The next schema change tempts an in-place edit: that needs its own ADR, not this one.
