# RAG-2.3 — Schema: chat sessions and messages, with the sources of each answer

## Problem
The database holds accounts and the corpus (`documents`, `chunks`) but nowhere to keep a conversation. Chat (4.2 to
4.4) must store who asked, what was asked, what was answered, and which chunks the answer was built from. Without the
sources stored per answer, 4.3 (sources under each answer) and the evaluation of answers (5.x) have nothing to read.

## Goal / business value
Ranked goal 1 (learn RAG) and 2 (measured quality): the chunk ids behind each answer are what lets a run be inspected
and compared. P3 (never guess) is served later by 4.5; the schema only has to allow an answer with zero sources.
P1 and P2 untouched. P4: three small tables, negligible memory.

## Scope
- in: tables `chat_sessions`, `chat_messages`, `chat_message_sources` (snake_case, rule 5 of `api-conventions.md`);
  new Alembic revision `0003_chat` (ADR-111); SQLAlchemy models; tests on real Postgres; glossary, architecture, ADR.
- **out (explicit):** any service, repository, router, schema (Pydantic) or `openapi.json` change (4.2, 4.4); history
  retrieval and listing; SSE; deciding who may read a session (auth rule, 4.4); filling sources (4.2/4.3);
  retrieval scores or prompts on a message (add when evaluation needs them, by a new revision); a title generator;
  editing `0001_init` or `0002_documents_chunks` (frozen); any `client/` change.

## Acceptance criteria
- [x] AC1 Given an empty Postgres, when migrations run to head, then `chat_sessions`, `chat_messages` and
      `chat_message_sources` exist with the columns and indexes the models declare.
- [x] AC2 Given a session with a user message and an assistant message, when two chunks are linked to the assistant
      message with ranks 1 and 2, then reading the message's sources returns those chunk ids in rank order
      ("a message row stores its source chunk ids").
- [x] AC2b Given a user and an assistant message saved in one transaction, when the session's messages are read, then they come back as user, assistant.
- [x] AC3 An assistant message with no sources is valid (the "not found in the docs" answer, P3).
- [x] AC4 The database refuses: a message with an unknown `session_id`, a source with an unknown `message_id` or
      `chunk_id`, a session with an unknown `account_id`, a `role` other than `user` or `assistant`, and the same chunk
      linked twice to one message, and two sources with the same rank in one message.
- [x] AC5 `alembic check` finds no difference between the models and the database at head.
- [x] AC6 Given the database at head, when it steps down to `0002_documents_chunks` and up again, then both succeed,
      the three chat tables are the only objects removed, and accounts, documents and chunks are untouched.
- [ ] AC7 All checks of the command map pass for `api/` (ruff check, ruff format --check, mypy, unit, db, e2e).
      Met except the tests that need a Redis on `localhost:6379` (5 e2e, 1 db probe): none was running here; see the PR.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| Chunk soft-deleted by a later re-ingestion (3.5) | The source row keeps pointing at it (the row still exists); readers filter `deleted` themselves | rule 4 |
| Chunk later hard-removed | Refused by `RESTRICT`; nothing deletes chunks today | convention |
| Account soft-deleted | Its sessions stay; filtering is a service concern | rule 4 |
| Message order inside a session | By `seq`, a database identity column. `created_at` is not used: a question and its answer are saved in one transaction and share a timestamp | decided by the maintainer |
| Two sources with the same rank in one answer | Refused by the unique index on `(message_id, rank)` (added after the self-review, maintainer's decision) | AC4 |
| Same chunk twice in one answer | Refused by the unique index on `(message_id, chunk_id)` | AC4 |
| Downgrade past `0003` | Drops the three tables and every stored conversation; stated in the revision docstring | ADR-111 |

## Open questions
| # | Question | Assumed answer | Needs a human? |
|---|----------|----------------|----------------|
| 1 | How are the sources stored | Join table `chat_message_sources` (message_id, chunk_id, rank) | answered |
| 2 | `role` as Postgres enum or text | Text with a named CHECK (`user`, `assistant`): no enum type to create and drop in the revision, no `system` role stored (the prompt is not a message) | Yes, at approval |
| 3 | Does a session belong to an account | Yes, `account_id` NOT NULL, FK to `"Account".id` RESTRICT; `title` nullable | Yes, at approval |
| 4 | Soft delete on the three tables | Yes on all, including the join table, so every table follows rule 4 | No |
| 5 | Prefix | `chat_` on all three tables, glossary term "chat session" and "message" | No |
