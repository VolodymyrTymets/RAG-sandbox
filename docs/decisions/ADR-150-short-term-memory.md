# ADR-150 — Short-term memory: a conversation graph with a Postgres checkpointer, a token budget and a summary that only the rewrite reads

- **Date:** 2026-12-25
- **Status:** accepted; the memory that outlives a chat is ADR-151 (RAG-6.13): it feeds the rewrite only, as this one does, and its recalled text stays out of the checkpoint tables
- **Deciders:** maintainer (signed plan of RAG-6.12: the checkpointer replaces the history reads, the summary runs on `qwen3:8b`, everything at `num_ctx` 4096, memory feeds the query rewrite only)
- **Ticket:** RAG-6.12

## Context
Until now the chat turn graph (ADR-148) kept nothing between turns. The only memory was a read of the stored turns (`ChatHistoryService.recent_turns`, today on `ChatHistoryTurnsService`) for the
query rewrite (ADR-139), with a turn count and no limit on size, no summary, and no `num_ctx` set on the model, so a prompt that did not fit was cut from its
start by Ollama, the rules first, without an error. The maintainer's guide asks for a token budget, trimmed recent messages, a summary of older turns, an explicit
`num_ctx`, and a thread per conversation with a checkpointer.

## Decision
- **One conversation graph around the turn graph.** `load → answer → remember`: `answer` runs the turn graph of ADR-148 unchanged (compiled with
  `checkpointer=False`, called with `ainvoke`), and only its answer and an `abandoned` flag cross back, so the chunks and the loop's counters are never
  persisted. `ConversationState` holds `messages` (a human and an AI message per turn, the last 20 turns), `summary`, `turns`, and the per-turn `question`,
  `answer` and `abandoned`, which `load` resets each run.
- **The checkpointer replaces the history reads.** `thread_id` is the chat session id; a new chat gets its id from the route (`new_id()`) before the turn starts, and
  `record_turn` creates the chat with it. `chat_messages` stays what the UI reads and the source a lost or stale state is rebuilt from.
- **The state is kept in step with the tables by a count.** `load` compares `turns` with the number of stored turns (`count_turns`: the live assistant messages of
  the chat). A missing checkpoint, a state ahead of the tables (`remember` ran and `record_turn` failed) or behind them is rebuilt from the last 20 turns, and `turns` is
  set to the whole count, so a chat of 25 turns is rebuilt once and not on every turn. A rebuild loses the summary.
- **The memory feeds the query rewrite only (P3).** The answering prompt never holds a turn or the summary and is byte-identical to today's. The probe of the analyze
  gate (R0): with the history as messages `qwen3:8b` answered from it in 6 of 6 runs, a summary labelled as not a source in 3 of 3, and with no history 0 of 3, where the
  right answer is "not found in the docs". The decision of ADR-124, "earlier turns are not put in the prompt", stands, for that reason now measured.
- **A token budget, estimated.** `PromptBudget` counts with `count_tokens_approximately` (4 characters and 3 tokens a message; it read high on English, 1,380 against
  1,150 in R0, the safe side). The rewrite prompt is built to fit: the last `CHAT_REWRITE_HISTORY_TURNS` turns (ADR-139's slice and `ANSWER_LIMIT` unchanged) are trimmed
  further from the oldest, whole turns only, with `trim_messages`, to `CHAT_HISTORY_BUDGET` or what `num_ctx` leaves. The answering prompt is checked, not changed: its
  size plus `CHAT_ANSWER_RESERVE` against `num_ctx`, a warning with numbers and never text.
- **`num_ctx` is 4096 on every call**, Ollama's default and run 0's value, so the eval and the baseline are unchanged (P2, ADR-133). It is set explicitly in
  `create_chat_model`, the one factory, and recorded by `RunSettings` only when it differs.
- **A summary after the answer, only with the rewrite on.** `ThreadSummarizer` runs in a background task after `record_turn`, so `done` does not wait for it. It takes the
  oldest whole turns older than the ones the rewrite reads, once they pass `CHAT_SUMMARY_ABOVE` tokens, in a batch that fits one call (`summary_allowance`), asks `qwen3:8b`
  (temperature 0, structured reply, `CHAT_SUMMARY_MAX_TOKENS`) to extend the old summary, and removes exactly those messages. Order: read and pick the batch; call the model with
  no lock and no graph run open; take the chat's lock and read again; write only if `turns` is unchanged, else drop the result. A model that does not answer leaves the state as it
  was. `CHAT_SUMMARY_MODEL` is blank, meaning the chat model: a second model (`qwen3:1.7b`) evicted `qwen3:8b` on the 16 GB machine and cost 2.6 s a reload (R0, P4).
- **One turn at a time per chat.** A per-chat lock (`ThreadLocks`, one process) is held from before `load` until the turn is stored or abandoned. A second turn of the same chat waits.
- **The checkpoint tables are made by `python -m app.cli --setup-checkpointer`**, which the compose `migrate` service runs after `alembic upgrade head` (ADR-147: the app never
  migrates). Alembic ignores the four tables (`include_name`). The pool and the saver are built in the app's lifespan, which opens the pool without waiting for Postgres, so the app
  boots with it down. With no `DATABASE_URL` the saver is in memory.
- **Only safe types are read back from a checkpoint.** The library's serializer by default imports and calls any type a stored row names; the saver gets
  `JsonPlusSerializer(allowed_msgpack_modules=None)`, so someone who can write the four tables cannot run code in the API. A new type in `ConversationState`
  outside the library's safe list has to be named there.
- **Where the code is** (maintainer review of PR #57): the graph's memory steps are `app/graph/memory/nodes.py`; the summary is `app/graph/memory/summarize/`,
  with the token budget, the summary writer, the summary tasks and the per-chat locks in its `utils/`. So `ChatService` and `QueryRewriter` import the
  budget from `app/graph/`. The stored chats are `app/services/chat/chat_history/`: `ChatHistoryService`, `ChatHistoryTurnsService` (which extends it) and `ChatMemory`.
- **Failures.** A checkpoint store that is down before the first token is a 503 and no byte of the stream; after the last token it is an `error` event and the turn is not stored.
  The log names the class of the error, never the question, the answer or the connection string.
- **Dependencies (approved under C2):** `langgraph-checkpoint-postgres` 3.3.0 (MIT) and `psycopg[binary,pool]` (psycopg 3.3.11, psycopg-binary, psycopg-pool 3.3.4), beside asyncpg, which
  stays the app's driver. About 12 MB installed. **psycopg, psycopg-binary and psycopg-pool are LGPL-3.0-only**: used unmodified as installed libraries, which that licence allows,
  but it is the first LGPL dependency of the project. **Accepted by the maintainer, 2026-12-25.**

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| Keep reading `recent_turns` and add a summary column to `chat_sessions` | no thread per chat, no checkpointer to learn (goal 1); the maintainer chose the checkpointer |
| The checkpointer beside the history reads (both) | two sources for one fact; the count guard is needed either way, and the reads add a query per turn |
| History or summary in the answering prompt | the probe: the model answers from it instead of "not found" (P3); and it changes the baseline prompt (P2) |
| A second small model (`qwen3:1.7b`) for the summary | evicts `qwen3:8b`, 2.6 s to reload, over the 16 GB machine (P4) |
| `num_ctx` above 4096 | changes run 0's frozen condition; more memory (P4) |
| The turn graph as a subgraph node of the parent | its keys would be written back to the parent state; `ainvoke` from a node lets only the answer cross |
| A summary written in the turn, before `done` | adds the model's time to every turn that crosses the threshold |

## Consequences
- The default path now does `count_turns` and one checkpoint read and one write each turn, even with the rewrite off; the rewrite is off by default (ADR-140), so the visible effect of
  the memory needs `CHAT_QUERY_REWRITE=true`, and the summary is written only then. Flipping that default is a new baseline of its own.
- The checkpoint tables hold a second copy of every question and answer, outside the soft delete of `chat_messages` and with no expiry, as Langfuse does (ADR-132). Nothing deletes
  checkpoints: one per turn with `durability="exit"`. Deleting a chat leaves its checkpoints. A turn
  that fails or is abandoned can still write a checkpoint: for a new chat it is a thread with the question and no `chat_sessions` row, so a clean-up by chat would miss it.
- A turn older than `CHAT_REWRITE_HISTORY_TURNS` and under `CHAT_SUMMARY_ABOVE` tokens is in neither the rewrite nor the summary until a batch is written.
- Locks and the task set are per process: a second API process would need a lock in Postgres.
- Memory cost (P4): no model is added; the summary call is `qwen3:8b` already loaded, and `ollama ps` shows only `qwen3:8b` and `bge-m3` during it.
- Answer quality is not measured against run 0 (the ticket); the eval answers each question as a single turn at 4096.

## Revisit when
The rewrite is turned on by default (a new baseline), the API runs as more than one process, checkpoints need to be deleted with their chat, or a measured gain from a summary
model other than the chat model justifies a second one on a bigger machine.

> Renamed in RAG-6.13-refactoring: `ChatTurnsService` is now `ChatHistoryTurnsService`; the text above uses the new name.
