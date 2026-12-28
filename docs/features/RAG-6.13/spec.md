# RAG-6.13 — Long-term memory: a per-user store, recall before the answer, remember in the background

## Problem
A chat forgets the user when it ends. A new chat starts blank: the user's stack, preferences and past decisions have to be repeated, and the query rewrite (6.4, 6.12) has nothing to make a first question standalone with. 6.12 gave a chat a memory of its own turns; nothing outlives the chat.

## Goal / business value
Goal 1 (learn RAG): the second half of the memory chapter of the guide (section 6): a Store with a semantic index, namespaced by user, written by a background extractor. It is a small RAG over personal data, so isolation and deletion matter more than recall quality. Not measured against run 0 (the ticket); P1 (local) and P3 (no guessing) bind it.

## Scope
- in, in two stacked PRs (A: store, recall, extraction, API routes; B: the client page and the tracing): `AsyncPostgresStore` with a bge-m3 index (1024 dims), namespace `("memories", account_id)` with the account taken from the JWT; a `recall` step first in the turn graph, before `rewrite` (not in the conversation graph: its state is persisted, AC12); a `remember` extractor after the answer, in the background, through the Kafka topic `chat.turn.completed`; API routes to list and delete a user's memories; a client page to view and delete them; recall and remember traced in Langfuse; always on, no switch.
- Decided by the maintainer (2026-12-28): recalled memories feed the **query rewrite only**, never the answering prompt (ADR-150, P3). Work is stacked on the 6.12 branch.
- **out (explicit):** memories in the answering prompt; editing a memory (view and delete only); a profile document (collection only, guide 6.6); episodic and procedural memory; LangMem; consolidation or expiry jobs; a second model; a second API process; any score against run 0; the admin upload (7.1).

## Acceptance criteria
- [x] AC1 Given a user whose message says "I use NestJS 11 with Prisma", when the turn is stored, then within a short while the extractor has written one memory for that account and no other account sees it.
- [x] AC2 Given a memory exists and `CHAT_QUERY_REWRITE=true`, when the user asks a question in a **new** chat, then recall finds the memory, the rewrite gets it and the search query is rewritten with it; the answering prompt is byte-identical to today's.
- [x] AC3 Given no memory for the account, the whole turn (prompt, search, stored turn, trace shape) is as before 6.13, so run 0 and the eval are unchanged.
- [x] AC12 A recalled memory's text is written to no checkpoint table, so deleting a memory removes it everywhere but Langfuse.
- [x] AC4 Given two accounts, recall, the list route and the delete route never return or touch the other's memories (tested with real Postgres).
- [ ] AC5 (the routes are done in PR A; the page is PR B) `GET /api/v1/memories` lists the signed-in account's memories; `DELETE /api/v1/memories/{key}` removes one (404 for another account's key); the client page `/memories` shows them and deletes one.
- [x] AC6 The extractor sees the turn and the existing memories nearest to it (at most 10, inside `num_ctx`) and returns add, update or delete operations; an operation naming a key the account does not hold is dropped and logged, never applied.
- [x] AC7 A turn that fails to store or whose client left sends no event; the send runs in the background, so a dead or slow Kafka neither delays `done` nor fails the turn nor stops the app booting (logged by error class).
- [x] AC8 `done` does not wait for the extractor; the extractor is a separate process (`memory` service) and a dead Ollama or Postgres leaves the event uncommitted.
- [ ] AC9 (PR B) Recall and remember each appear in Langfuse (recall inside the chat trace, remember as its own trace) with the memories found or written; with tracing off nothing changes.
- [x] AC10 The store tables are made by the one-off `migrate` step (`--setup-memory-store`), never by the app (ADR-147); Alembic ignores them.
- [ ] AC11 (not met as written: ADR-151 accepts the health residual risk) No instruction, secret or sensitive personal data is written (prompt rule plus a check of the extractor on a hand-written set); the stored text is a short fact, at most 300 characters.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| First question of a new chat, memories recalled, rewrite on | the rewrite runs with the memories although there are no earlier turns | plan (assumption 3) |
| Rewrite off (the default) | memories are recalled and traced, nothing reads them; the extractor still runs | spec: "always on" |
| Store or Postgres down before the first token | 503, no byte of the stream (as the checkpointer, ADR-150) | ADR-148 pattern |
| Extractor model down | event stays uncommitted, process exits 1, restarts (as `ingest`, ADR-118) | ADR-118 |
| The extractor invents a key | operation dropped, logged by class and count | AC6 |
| The user asks to be forgotten | delete in the page; the same fact can be extracted again from a later turn: a known limit | plan risk 3 |
| Duplicate event (at-least-once) | the extractor sees the earlier result among the existing memories and does not add it again | guide 6.7 |
| A user holds the cap (`MEMORY_MAX_PER_USER`, 100) | `add` operations are dropped and logged until one is deleted | plan |
| Deleted account | its memories are not read or listed (the routes refuse a deleted account) | api-conventions |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Recall target | query rewrite only | answered (2026-12-28) |
| 2 | Branch base | stacked on `feat/RAG-6.12-short-term-memory` | answered (2026-12-28) |
| 3 | The rewrite today skips a chat's first question; memories only help there | with memories recalled the rewrite also runs on a first question | answered: accepted by the maintainer, 2026-12-28 (plan approval question; reverses ADR-139's "already standalone") |
| 4 | Event carries ids (`account_id`, `session_id`, `seq`), not the text | the extractor reads the turn from `chat_messages` (D8, G1) | no |
| 5 | Langfuse already holds questions and answers (ADR-132); memory text in a trace is a third copy | trace the memory text, it is local | answered: accepted by the maintainer, 2026-12-28 (plan approval question) |
| 6 | The user's delete of a memory is a hard delete (api-conventions 4 says soft) | hard delete: a soft-deleted memory would still be a stored copy the user asked to forget | answered: accepted by the maintainer, 2026-12-28 (plan approval question) |
| 7 | Two stacked PRs: A = store, recall, extraction, routes; B = page and tracing | split (F2, A4) | answered: accepted by the maintainer, 2026-12-28 (plan approval question) |
| 8 | Extractor model | `qwen3:8b` (`MEMORY_EXTRACT_MODEL` blank = chat model, as the summary, ADR-150) | no |
