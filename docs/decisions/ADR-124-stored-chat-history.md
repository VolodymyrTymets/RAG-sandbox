# ADR-124 — Store each finished chat turn, and read chats back by their owner

- **Date:** 2026-12-10
- **Status:** accepted; "earlier turns are not put in the prompt" still holds, now with its reason measured (ADR-150, P3)
- **Deciders:** maintainer
- **Ticket:** RAG-4.4

## Context
Task 4.4 says a reloaded chat shows earlier messages. The tables exist (ADR-113) and nothing writes them. The stream holds no database
connection while the model generates (ADR-117), and access tokens are checked by signature only.

## Decision
- **A turn is stored whole, after the answer.** Question, answer and sources are one transaction, run after the last `token` and before
  `sources` and `done`. A stream that ends with `error`, or that the client leaves, stores nothing. If storing fails, the stream ends with
  `error` (`SERVICE_UNAVAILABLE`, `NOT_FOUND` if the chat is gone, or `INTERNAL_SERVER_ERROR` for any other database error,
  which is logged by its class only).
- **A chat is made by its first turn.** The request has an optional `session_id`; `done` carries the id of the chat the turn is in. The chat's
  title is the first 80 characters of the first question.
- **One row per chunk given to the model** (`rank` 1 nearest), none for a "not found in the docs" answer (ADR-122).
- **Turns of one chat do not interleave.** The write updates the chat's `updated_at` first, which locks its row until the commit.
- **`ChatHistoryService` owns short sessions and commits**, as `SqlDocumentStore` does, an exception to "services flush, routes commit".
- **Only the owner reads a chat.** Another account's chat, an admin included, is a 404 `NOT_FOUND`, the same as one that does not exist.
- **The chat routes refuse a deleted account** (`live_account`: 401 with the Bearer challenge, as `GET /account`). `POST /search` stays
  token-only: it hands out public docs, not personal data.
- **Two read routes:** `GET /chat/sessions` (most recently used first) and `GET /chat/sessions/{session_id}/messages` (oldest first), both
  paged as the other lists are (`limit`, `offset`).
- **The sources of a stored answer outlive re-ingestion.** Reading them does not filter `deleted` on chunks or documents, an exception to
  rule 4 of `.claude/rules/api-conventions.md`: the row records what the answer was built from, and ADR-121 soft-deletes replaced chunks.
- **Earlier turns are not put in the prompt.** That changes a frozen baseline setting (P2); query rewriting is 6.4.

This replaces two points of ADR-117: `done` was `{}`, and the chat was stateless.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| Store the question before the model is asked | a failed answer leaves a question with none, and the turn is two transactions |
| `POST /chat/sessions` before the first question | a second round trip, and empty chats when the user never asks |
| The chat id in a first stream event | it names a chat that may never be stored |
| A request session held through the stream | holds a pooled connection for the whole generation (ADR-117) |
| Sources stored as file and heading entries | loses which chunks were given to the model (ADR-113) |

## Consequences
- A client that loses the connection after the write but before `done` does not learn the new chat's id. The chat is in the list.
- A read of the messages runs a few small queries: the account, the chat, the count, the page and its sources.
- A question or session id with a NUL character is now a 422: Postgres text cannot hold one.
- Memory (P4): rows of text and ids; no new service or model.
- Follow-ups: the chat page (4.6), earlier turns in the prompt (6.4), renaming and deleting chats (not in the scope breakdown).

## Revisit when
Accounts can be deleted or chats removed (the write and the read routes then need to agree on what stays), or evaluation (5.x) needs the
distance of each source stored.
