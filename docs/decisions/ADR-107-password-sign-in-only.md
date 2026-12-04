# ADR-107 — Keep password sign-in only and remove the unused starter modules

- **Date:** 2026-12-04
- **Status:** accepted
- **Deciders:** maintainer
- **Ticket:** RAG-1.1

## Context
The starter kit shipped OTP sign-in, sign-up, password restore, a notifier with email and SMS jobs, notification and deleted-history tables and Sentry. No task of this project needs them, and Sentry is a cloud service. Supersedes the OTP part of ADR-103.

## Decision
Users sign in with email and password. They are created by the seeds, with one development password written in `api/app/seeds/items/init_admin.py`. Seeds with users run in development environments only. The modules above, their tables and columns (revision `0003_drop_unused`) and the `sentry-sdk` dependency are removed. `files`, roles, profiles, the arq worker and `ping` stay.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| Seed password from an environment variable | the maintainer chose a fixed one, which is simpler for a local test project |
| Keep sign-up | users are seeded |

## Consequences
- Positive: less code, and no path that sends error reports off the machine.
- Accepted cost: the password is public. It protects local sample data only, and the stack publishes ports on loopback.
- Accepted cost: data in the dropped tables is not recovered by a downgrade.
- Follow-ups: a database seeded before this change has users without a password; reset it.

## Revisit when
The project gets real users or is deployed anywhere.
