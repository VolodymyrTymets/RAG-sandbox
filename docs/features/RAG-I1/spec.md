# RAG-I1 — feature folders in the API

## Problem
`api/app/services/`, `models/` and `schemas/` are flat lists of modules. Auth, files, ingestion and chat code sit side by
side, and nothing says where a new module belongs.

## Goal / business value
Goal 1 of BUSINESS_MODEL.md (understand each technique): ingestion and chat can each be read as one folder. Source: task
I1 of the scope breakdown ("Issues").

## Scope
- in: group `services/`, `models/` and `schemas/` into `auth/`, `files/`, `embedding/`, `chat/` (maintainer's choice,
  2026-12-10); the rule file `.claude/rules/api-project-structure.md`; the docs that name moved paths.
- **out (explicit):** any behaviour, route, table or JSON change; splitting `routers/`, `core/`, `cli/`, `seeds/`,
  `workers/` or `tests/`; renaming classes, functions or module files; moving `dependencies.py` or `chunking` into `core`.
- The task text says `api/services/`; the code is in `api/app/services/`, and it stays under `app/`.

## Where each module goes
| Folder | services/ | models/ | schemas/ |
|--------|-----------|---------|----------|
| `auth/` | `password_auth`, `tokens`, `account`, `account_role`, `account_profile` | `account`, `account_role`, `account_profile` | `auth`, `account`, `account_role`, `account_profile` |
| `files/` | `files`, `file_assert` | `file` | `files` |
| `embedding/` | `chunking`, `corpus_publisher`, `document_consumer` | `document`, `chunk` | `document_events` |
| `chat/` | `chat`, `chat_prompt`, `retrieval` | `chat_session`, `chat_message` | `chat` |
| top level | `health` | `system` | `health` |

`services/auth.py` and `models/auth.py` are one-line placeholders with no code; they are deleted, because a module and a
package cannot share a name.

## Acceptance criteria
- [x] AC1 Every module sits where the table says; no other module is left at the top level of the three packages.
- [x] AC2 The app, the arq worker and the `ingest` consumer start from the rebuilt image.
- [x] AC3 The existing tests pass; the only test changes are old module paths (imports, patch targets, logger names,
      comments, sample input strings), plus the new layout test; no expected value or assertion changes.
- [x] AC4 `api/openapi.json` is byte-identical after re-export, and no Alembic revision is added.
- [x] AC5 `.claude/rules/api-project-structure.md` describes the layout and where a new module goes.
- [x] AC6 `from app.models import X` still works for every model.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| A model module not imported by `app/models/__init__.py` after the move | its table would vanish from `Base.metadata`; the existing metadata and migration tests must fail | existing tests |
| Logger names | they follow the module path (`app.services.embedding.document_consumer`); log text is unchanged | assumed, nothing configures them by name |
| An old import path (`app.services.account`) | fails with `ModuleNotFoundError`; no shim, the only consumer is this repo | assumed |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Should `routers/` be split too? | No: the task and its done-criterion name services, models and schemas only | no |
| 2 | Ticket ID for a task called `I1` | `RAG-I1` | no |
