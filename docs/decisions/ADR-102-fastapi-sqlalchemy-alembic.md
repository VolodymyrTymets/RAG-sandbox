# ADR-102 — Serve REST with FastAPI over async SQLAlchemy and Alembic

- **Date:** 2026-12-03 (recorded retroactively, not re-litigated)
- **Status:** accepted
- **Deciders:** maintainer
- **Ticket:** none

## Context
The starter kit is a REST API on Postgres.

## Decision
FastAPI under `/api/v1`, SQLAlchemy async with asyncpg, Alembic migrations, and a committed generated `openapi.json`.

## Consequences
- Positive: typed boundary and a contract file the client can follow.
- Accepted cost: schema changes need a migration and a regenerated contract.

## Revisit when
The chat needs something REST with SSE cannot do.
