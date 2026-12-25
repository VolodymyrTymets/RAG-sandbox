# RAG-6.12 — Short-term memory: a token budget, trimmed history, a summary, an explicit `num_ctx`

## Problem
The turn graph (6.10) runs once per turn and keeps nothing; the history lives only in the chat tables (4.4) and is read back per request for the query rewrite (6.4, ADR-139). The rewrite has no limit on what it is given beyond a turn count, no summary of older turns, and the chat model's `num_ctx` is left at Ollama's default (4096): a prompt that does not fit is cut silently from the start, rules first (guide, section 5.1).
Earlier turns must **not** reach the answering prompt: the probe of the analyze gate (2026-12-25) showed `qwen3:8b` answers from the conversation instead of "not found in the docs" in 6 of 6 runs (P3).

## Goal / business value
Goal 1 (learn RAG: short-term memory, the guide's section 5, the LangGraph checkpointer of chapter 3). Not a search technique, so goal 2 does not apply: not measured against the baseline (the ticket). Non-negotiables: P1 local; **P3 by construction** (memory feeds the search only; the answering prompt never holds history or summary); P2 (`num_ctx` 4096 is run 0's value, the answering prompt is byte-identical); P4 (no model added: the summary uses the one already loaded).

## Scope
- in: a token budget that governs the chat's model prompts (the answering prompt is checked to fit `num_ctx`; the rewrite prompt is built from summary, recent messages and question within it); recent messages through `trim_messages`; a conversation graph with one `thread_id` per chat session and a Postgres checkpointer holding messages and summary, which **replaces the history reads** of the route; a summary of older turns written after the answer by `qwen3:8b`; `num_ctx` set explicitly (4096) on every `qwen3:8b` caller; ADR-150.
- **out (explicit):** the history or summary in the answering prompt; changing `CHAT_QUERY_REWRITE`'s default (off; turning it on is a new baseline, ADR-140); long-term memory; measuring answer quality against run 0; raising `num_ctx` above 4096; UI or SSE changes; cleaning up the checkpoints of deleted chats; CI changes.

## Acceptance criteria
- [x] AC1 Given a chat with earlier turns and `CHAT_QUERY_REWRITE=true`, when the user asks a follow-up, then the rewrite prompt holds the summary (if any), the last `CHAT_REWRITE_HISTORY_TURNS` turns (answers cut as today) trimmed further from the oldest only if they exceed `CHAT_HISTORY_BUDGET`, and the question, and its estimated size is below `CHAT_NUM_CTX`.
- [x] AC2 The answering prompt is byte-identical to today's for every chat, with or without history or summary, and its estimated size plus `CHAT_ANSWER_RESERVE` is checked against `CHAT_NUM_CTX` (a warning names the numbers, never the text).
- [x] AC3 Given a history longer than the budget, the oldest whole turns are dropped from the rewrite prompt first, it never starts with an answer, and a turn bigger than the budget is dropped as a whole (the per-answer cut of ADR-139 stays).
- [x] AC4 Given `CHAT_QUERY_REWRITE=true` and the turns older than the kept ones pass `CHAT_SUMMARY_ABOVE` tokens, then after the answer a summary of the oldest whole turns that fit the summary call's `num_ctx` is written by the small model, extending the previous summary, and exactly those messages leave the state, the rest waiting for a later turn; the answer and `done` do not wait for it. With the rewrite off nothing reads a summary, so none is written.
- [x] AC5 After an API restart, a follow-up in an old chat is rewritten with its earlier messages and summary (from the checkpoint; thread_id = chat session id).
- [x] AC6 A chat with no checkpoint (made before 6.12, or a new chat), or whose checkpoint disagrees with the stored turn count, is rebuilt from the last 20 turns of `chat_messages` (once, not on every turn) and the turn works; a new chat (no row yet) is not a 404.
- [x] AC7 A client that leaves mid-answer, or a turn that fails to store, leaves no half turn in memory, and the next turn on that thread is answered normally.
- [x] AC8 `ollama ps` shows `qwen3:8b` at CONTEXT 4096 set explicitly, with no reload between callers; the eval records `num_ctx` and run 0's conditions do not change.
- [x] AC9 The checkpoint tables are created by the one-off `migrate` step, never by the app (ADR-147).
- [x] AC10 A follow-up whose answer is only in the earlier turns or the summary, not in the docs, answers "not found in the docs".

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| New chat (no `session_id`) | the route makes the chat id first (`new_id()`), uses it as `thread_id`; `record_turn` creates the chat with it | plan |
| The small model is down or not pulled | the summary is skipped, logged by error class; the turn is unaffected; history is trimmed by budget meanwhile | plan |
| Checkpoint database down | 503 before the stream; a failure after the first token is an `error` event | ADR-117 |
| Two turns of one chat at once | one lock per thread, held from before the state is loaded until the turn is stored | plan |
| `CHAT_QUERY_REWRITE` off (the default) | the checkpoint keeps the messages; no rewrite, no summary, the turn is as before | plan (assumption) |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Where does the memory live? | checkpointer replaces history reads (maintainer, 2026-12-25) | answered |
| 2 | Summary model | `qwen3:8b`: R0 showed `qwen3:1.7b` evicts it from memory (maintainer, 2026-12-25) | answered |
| 3 | `num_ctx` | 4096 everywhere (maintainer, 2026-12-25) | answered |
| 4 | Memory vs P3 | memory feeds the rewrite only (maintainer, 2026-12-25) | answered |
| 5 | With the rewrite off by default, memory has no visible effect until `CHAT_QUERY_REWRITE=true`; flipping that default is a new baseline (ADR-140) | not flipped | yes, at review |
