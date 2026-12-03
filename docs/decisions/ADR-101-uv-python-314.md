# ADR-101 — Use uv and Python 3.14 for the backend

- **Date:** 2026-12-03 (recorded retroactively, not re-litigated)
- **Status:** accepted
- **Deciders:** maintainer
- **Ticket:** none

## Context
The backend came from a starter kit with `uv.lock` and `.python-version`.

## Decision
`api/` uses uv as its only dependency manager and Python 3.14.

## Consequences
- Positive: one lockfile; uv fetches the interpreter.
- Accepted cost: new libraries (LangChain, Ragas) must support Python 3.14.
- Follow-ups: check that support before adding each one.

## Revisit when
A needed library does not support 3.14.
