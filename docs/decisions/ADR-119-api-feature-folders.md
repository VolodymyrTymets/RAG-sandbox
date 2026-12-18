# ADR-119 — Group the API's services, models and schemas into feature folders

- **Date:** 2026-12-10
- **Status:** accepted
- **Deciders:** maintainer
- **Ticket:** RAG-I1

## Context
`app/services/`, `app/models/` and `app/schemas/` were flat. Auth, files, ingestion and chat modules sat side by side,
and nothing said where a new one goes. Task I1 of the scope breakdown asks for folders such as `services/auth/`,
`services/files/` and `services/embedding/`, with the same split for models and schemas.

## Decision
- The three packages have the same four folders: `auth`, `files`, `embedding`, `chat`. Cross-cutting modules
  (`health`, `system`) stay at the top level. The layout is described in `.claude/rules/api-project-structure.md` and
  enforced by `tests/unit/test_feature_layout.py`.
- The ingestion folder is called `embedding`, as the task names it: storing embeddings (task 3.4) lands there.
  `retrieval` also embeds (the question), but belongs to answering, so it is in `chat`.
- Feature `__init__.py` files re-export nothing, unlike `app/core/events/__init__.py`: features import from each
  other (`auth` uses `files`), and re-exports would turn that into import cycles. `app/models/__init__.py` keeps
  re-exporting every model, which is what registers the tables.
- No compatibility modules at the old paths: only this repo imports them.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| A separate `accounts/` folder | the maintainer chose four folders; accounts and sign-in change together |
| Only `auth`, `files`, `embedding`, the rest flat | leaves chat and retrieval mixed with unrelated modules |
| `app/<feature>/{routers,services,models,schemas}` | a larger move than the task asks for; routers stay flat |

## Consequences
- Positive: a feature is one folder per layer.
- Accepted cost: longer import paths, some with a repeated word (`app.services.chat.chat`); logger names follow the
  new module paths; older ADRs and feature plans keep the old paths.
- Follow-ups: none.
- Amended by ADR-141 (RAG-6.5.0): retrieval is no longer in `chat`; it is the sixth feature folder `retrievals/`, and the folders are `auth`, `files`, `embedding`, `chat`, `eval` and `retrievals`.

## Revisit when
A feature folder grows past what can be read at a glance, or routers need the same split.
