---
description: Conventions of the FastAPI backend, confirmed by the maintainer - layers, transactions, errors, soft delete, table names, tests.
paths:
  - "api/**"
---

# Backend conventions

1. **Layers per feature.** `app/schemas/`, `app/services/` and `app/models/` group modules into feature folders (`api-project-structure.md`); `app/routers/` is flat and uses the feature name for the file. A route never builds a service: it takes `Depends(get_x_service)` from `app/dependencies.py`, so tests can swap it. One exception, chosen by the maintainer (PR #57): the chat route creates `ChatMemory`, the reader of one request's chat over an injected `ChatHistoryTurnsService`.
2. **Services flush, routes commit.** A service is a class over an `AsyncSession`. It may flush and never commits; the route handler calls `await session.commit()`.
3. **One error shape.** Services raise subclasses of `AppError` (`app/core/errors.py`). The handlers return `{"error": {"code", "message", "details"}}`; no route builds its own error body. Clients key on `code`. A new code needs an ADR.
4. **Soft delete.** Rows are flagged with `SoftDeleteMixin.deleted`, never removed, and every query filters the flag. (Code comments call this "rule P6".)
5. **Table names.** New tables (documents, chunks, chat) use `snake_case` table and column names. The existing PascalCase tables with camelCase columns stay as they are; do not rename them.
6. **Tests.** The folder sets the level: `tests/unit`, `tests/integration`, `tests/e2e` and `tests/eval` (scores of the search on a real model, ADR-129; collected only on a path). Database tests run against real Postgres (testcontainers); never mock the session or the database.

Code comments cite four-digit ADRs (`ADR-0001`...) and rules `P4`-`P7` from the starter kit this code came from. Those records are not in this repo. In `CLAUDE.md`, `P1`-`P4` are this project's non-negotiables and are unrelated.
