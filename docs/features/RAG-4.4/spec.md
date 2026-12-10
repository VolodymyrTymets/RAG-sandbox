# RAG-4.4 — Stored conversation history

## Problem
The chat stream (RAG-4.2, 4.3) stores nothing. A question and its answer are gone when the stream ends, so a reloaded
chat cannot show them. The tables for chat sessions, messages and sources exist (ADR-113) and are never written.
The scope breakdown says: "A reloaded chat shows earlier messages".

## Goal / business value
Ranked goal 1 (learn RAG): a stored turn keeps which chunks each answer was built from, so it can be looked at later.
It is also what query rewriting (6.4) needs.

## Scope
- in: `POST /api/v1/chat/stream` stores each complete turn; an optional `session_id` continues a chat;
  `GET /api/v1/chat/sessions` and `GET /api/v1/chat/sessions/{session_id}/messages`; ADR-124; docs; `api/openapi.json`.
- **out (explicit):** the chat page (4.6: no change to `client/`); earlier messages in the prompt (the prompt stays
  frozen, P2; 6.4); renaming or deleting a chat; reading another account's chat (admin included); storing a failed or
  abandoned answer; a relevance threshold (4.5); retrieval scores, prompt or model names in the tables.

## Acceptance criteria
- [x] AC1 Given no `session_id`, when an answer completes, then a new session of the caller holds the question and the
      answer, and `done` carries `{"session_id"}`.
- [x] AC2 Given the `session_id` of one's own session, then the turn is added to it, after the earlier ones.
- [x] AC3 Given turns were stored, when the messages of the session are read, then they come back oldest first with
      `role`, `content` and, for an answer, its sources: the same list the `sources` event showed.
- [x] AC4 The sessions list holds only the caller's sessions, most recently used first, with a title taken from the
      first question.
- [x] AC5 A `session_id` that is unknown, soft-deleted or another account's is a 404 `NOT_FOUND` on both routes that
      take one; no stream starts, nothing is embedded and nothing is written.
- [x] AC6 An answer "not found in the docs" is stored with no source rows. Otherwise one row per chunk given to the
      model, `rank` 1 for the nearest.
- [x] AC7 A stream that ends with `error`, or that the client leaves, stores nothing. If storing fails, the stream ends
      with `error` (`SERVICE_UNAVAILABLE`, `NOT_FOUND` if the chat is gone by then, `INTERNAL_SERVER_ERROR` for another
      database error), without `sources` or `done`.
- [x] AC8 No token, or a deleted account: 401. The question, answer and title appear in no log line (D8).
- [x] AC9 Prompt, `RETRIEVAL_TOP_K` and model options are unchanged (P2).

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| Source file changed since the answer (its chunks soft-deleted, ADR-121) | the stored answer still lists its sources | assumption (Q3) |
| Two answers finish in one session at once | each question stays next to its own answer | design |
| First question longer than 80 characters | title is its first 80 characters | assumption |
| Account has no sessions | `{"items": [], "total": 0}` | design |
| More messages than one page | `limit` / `offset` as the other list routes (20 by default, 100 at most) | convention |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Is "a reloaded chat shows earlier messages" proved by the API alone? | Yes: the page is 4.6 | decided: approved with the plan, 2026-12-10 |
| 2 | Does a follow-up question see the earlier turns? | No: that changes the frozen prompt (P2); 6.4 | decided: approved with the plan, 2026-12-10 |
| 3 | Are the sources of soft-deleted chunks still shown in history? | Yes: they record what the answer was built from. An exception to "every query filters the flag" | decided: approved with the plan, 2026-12-10 |
| 4 | Who may read a chat? | Only the account that owns it; an admin gets 404 like anyone else | decided: approved with the plan, 2026-12-10 |
| 5 | Is a question whose answer failed worth keeping? | No: a turn is one transaction (ADR-113) | no |
| 7 | Does a deleted account with a valid token get 401 on the three chat routes? | Yes, decided by the maintainer on 2026-12-10; `/search` stays token-only | decided |
| 6 | Field names | snake_case, as the chat and search schemas | no |
