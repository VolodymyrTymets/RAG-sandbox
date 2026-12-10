# ADR-113 — Chat tables, message sources in a join table, and message order by an identity column

- **Date:** 2026-12-08
- **Status:** accepted; amended by ADR-123 (the stored sources of an answer are read even when their chunks are soft-deleted)
- **Deciders:** maintainer
- **Ticket:** RAG-2.3

## Context
Chat (4.2 to 4.4) must store who asked, the question, the answer and the chunks the answer was built from. The scope breakdown says "a message row stores its source chunk ids" and leaves the shape open. ADR-111 says every schema change from RAG-2.2 on is a new revision.

## Decision
- Three tables, snake_case and soft-deleted (`.claude/rules/api-conventions.md`), in revision `0003_chat`: `chat_sessions` (owned by an account, `account_id` references `"Account"`), `chat_messages` and `chat_message_sources`.
- **Sources are rows in a join table**, `chat_message_sources (message_id, chunk_id, rank)`, with real foreign keys (`RESTRICT`), a unique index on `(message_id, chunk_id)` (a chunk is cited once) and one on `(message_id, rank)` (no two sources share a place, so the read order is never a tie). An answer with no sources ("not found in the docs", P3) has no rows. The ids are never stored as an array or JSON.
- **Messages are ordered by `chat_messages.seq`**, a `bigint generated always as identity`, not by `created_at`. A question and its answer are saved in one transaction, and `CURRENT_TIMESTAMP` is the transaction's start time, so both rows share it and the tie falls to the random uuid `id`. The database assigns `seq`, so the service never computes a position and two writers cannot collide. `ChatSession.messages` is ordered by it.
- **`role` is plain text with one named CHECK** (`chat_messages_role_check`: `user`, `assistant`), not a Postgres enum. No type has to be created and dropped by the revision, and `system` is never stored (the prompt is built per request). The Python `ChatMessageRole` builds the CHECK text; the column is not a SQLAlchemy `Enum`, so the database, not Python, refuses a bad value.
- The tables hold no retrieval scores, prompts or model names. Those are added by a new revision when evaluation (5.x) needs them.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| `text[]` column of chunk ids on the message | no foreign key: an id that points at no chunk is accepted |
| `jsonb` list of `{chunk_id, score}` | no foreign key and a weaker query story; scores are not needed yet |
| Order by `created_at` then `id` | a turn is one transaction, so the order of a question and its answer would be random |
| A per-session `position` column | the service must compute the next number and handle two writers |
| `clock_timestamp()` as the default of `created_at` | departs from the `CURRENT_TIMESTAMP` pattern and leans on clock resolution |
| Postgres enum for `role` | a type to create and drop with the revision for two values |

## Consequences
- One more table than the array would need, and a second query (or a `selectinload`) to read the sources of an answer.
- Sources keep pointing at a chunk after re-ingestion soft-deletes it (3.5); readers filter `deleted` themselves.
- Nothing may delete a cited chunk: `RESTRICT` refuses it.
- Memory (P4): three small tables of text and ids, negligible next to the stack in ADR-109.
- Rolling back `0003` deletes every stored conversation.

## Revisit when
Evaluation (5.x) needs per-source scores, or a conversation must be branched or edited.
