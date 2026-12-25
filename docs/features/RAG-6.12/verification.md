# RAG-6.12 — verification

## R0 — experiment before any code (2026-12-25)
Machine: 16 GB Mac, Ollama 0.40.25, Python 3.14.6, scratch venv pinned to `api/uv.lock` (`--constraint`) plus the two new packages; Postgres from the image the tests use (`pgvector/pgvector:0.8.7-pg16-bookworm`), a throwaway container. Scripts: scratchpad `r0/` (not in the repo). `api/` was not touched.

### (a) Context and memory
- `ollama ps` with no `num_ctx` given: `qwen3:8b` CONTEXT **4096**, 5.1 to 5.6 GB. The default is run 0's value, as the plan assumed.
- An explicit `num_ctx: 4096` after a default call: load time 1 ms, **no reload**.
- `qwen3:8b` and `bge-m3` stay loaded together. **Loading `qwen3:1.7b` evicts `qwen3:8b`** (`ollama ps` then lists `qwen3:1.7b` and `bge-m3`); the next `qwen3:8b` call reloads it in 2.6 s and evicts the other two. `qwen3:1.7b` itself loaded in 1.3 s. Swap in use was 3.4 of 4 GB while this ran. So the three models do **not** co-reside here: each summary would cost the next turn about 2.6 s plus the small model's own load. **This is the gate's "three models do not fit" condition.**

### (b) Subgraph under `AsyncPostgresSaver`
- The turn graph compiled with `checkpointer=False`, called from a parent node: events arrive with `astream(stream_mode="custom", subgraphs=True)` as `(namespace, event)` pairs (5 events for 4 tokens); with `subgraphs=False` there are **0**.
- `context` reaches the inner nodes; `stop` reaches the model: after the client left at piece 1 the model produced no further piece in 2.5 s.
- State round-trips: `messages` (Human, AI), `turns`, `question`, `answer`, `abandoned` read back through a new call. No chunk object was stored.
- `durability="exit"`: **1 checkpoint** for one turn.

### (c) Abandoned, failed and summary writes
- Two turns on one thread: 4 messages. An abandoned turn (stop after the first token): messages stay 4, turns stay 2. A failed turn (model raises before its first token): the run raises, messages 4, turns 2. The next turn is answered and remembered (6 messages, turns 3), because `load` resets `abandoned` and `answer` each run.
- A second write on the same thread (`aupdate_state` with a summary and `RemoveMessage` of the two oldest ids) works: 4 messages and the summary; the conversation graph then runs normally (6 messages, summary kept).
- After an abandoned or failed run `get_state().next` is `('answer',)`; the next turn still ran normally.

### (d) Rewrite with summary and history (`qwen3:8b`, 4096, temperature 0, structured reply)
Eight follow-ups, output in the scratchpad (`d_output.txt`): the subject was restored in 8 of 8 (guard, ValidationPipe, interceptors, TCP port, GraphQL resolvers, WebSocket gateways, CORS with Fastify); the standalone question came back unchanged; 1.0 to 2.4 s per call, prompts of 88 to 127 tokens. No fact outside the conversation was added (0 of 8). One rewrite dropped part of the question ("How do I secure those with a guard?" became "How do I secure WebSocket gateways ..."). The gate allows at most 1 invented fact in 8.

### P3 probe, re-run (`num_ctx` 4096, five real `guards.md` excerpts, the plan's system rules, 3 runs each)
- history as messages: answered from history in **6 of 6** ("5 retry attempts", "port 8877"), not "not found in the docs"
- fact only in a summary labelled as not a source: **3 of 3** answered from it (the gate saw 1 of 3)
- no history (control): **0 of 3**, "not found in the docs" each time
So the answering prompt stays free of history and summary (P3 by construction), as decided.

### New packages
`uv pip install -c <locked versions> langgraph-checkpoint-postgres "psycopg[binary,pool]"` installed 4 packages and moved no locked one: `langgraph-checkpoint-postgres` 3.3.0 (MIT), `psycopg` 3.3.11, `psycopg-binary` 3.3.11, `psycopg-pool` 3.3.4 (all three **LGPL-3.0-only**; note for ADR-150 and the PR).

### Gate verdict
Stop and report (B4): the three models do not co-reside. Everything else passed. Decision (maintainer, 2026-12-25): the summary uses `qwen3:8b`; the plan and spec were changed to match.

## Implementation evidence (R1 to R4)
Real Postgres (`pgvector/pgvector:0.8.7-pg16`, throwaway container), real Ollama (`qwen3:8b`, `bge-m3`), the real API (`uv run api`) with `CHAT_QUERY_REWRITE=true`, one seeded `guards.md` chunk. The scripts are in the session scratchpad, not in the repo.

- **R1** the real `create_chat_model` sent `num_ctx` 4096 on the default, temperature-0 and `num_predict` calls: cold load 1056 ms, then 1 ms and 0 ms, so no reload; `ollama ps` CONTEXT 4096.
- **R2** the rewrite prompt of a 12-turn history with `CHAT_REWRITE_HISTORY_TURNS=5` and `CHAT_HISTORY_BUDGET=300`: 5 turns would be about 641 tokens, 2 kept, the prompt sent about 298 of 4096; `qwen3:8b` rewrote "And how do I test them?" as "How are CORS and caching tested in the NestJS framework documentation?" in 5.8 s.
- **R3a** `alembic upgrade head && python -m app.cli --setup-checkpointer && python -m app.seeds` (the new `migrate` command) ends 0; `\dt` lists `checkpoint_blobs`, `checkpoint_migrations`, `checkpoint_writes`, `checkpoints`; `alembic check` reports no drift with them present (and fails without the `include_name` filter: the test was run both ways). `tests/e2e/test_docker_image.py` (the real image running the new command): 10 passed.
- **R3b** through the real route: question 1 created the chat with the id the route made (`fd96b702-...`), question 2 in it: 2 checkpoints, 4 `chat_messages`, state `turns 2`. API restarted: question 3 answered with no rebuild in the log, 3 checkpoints, state 3 turns and 6 messages, 6 stored messages. A client that left mid-answer: state stayed at 3 turns and 6 messages, 6 stored messages; the next question was answered and remembered (4 turns, 8 messages, 8 stored), still with no rebuild.
- **R4, AC5** (a restart does not lose the memory): after "What is a guard in NestJS?" and "And how do I apply it to one controller?" (searched as "How do I apply a guard to a specific controller in NestJS?"), a **new app instance** on the same chat got "And what does it return?" and searched "What does the `@UseGuards()` decorator return in the context of applying a guard to a controller in NestJS?".
- **R4, AC10 / P3**: "What was the very first question I asked you in this chat?" in the same chat searched as asked and was answered "not found in the docs"; the earlier turns steer the search and never reach the answering prompt (the HTTP test `test_the_second_turn_of_a_chat_is_rewritten_from_the_first` asserts the second prompt holds neither the first question nor its answer).
- **R5** (real Postgres, real `qwen3:8b`, `CHAT_QUERY_REWRITE=true`, `CHAT_SUMMARY_ABOVE=100`, six questions about guards in one chat): `done` came in 6.0, 4.8, 3.2, 2.2, 4.4 and 8.9 s (the summary task is awaited after the timing). After question 4 the state held 4 turns and 8 messages and no summary; after question 5 the two oldest turns had moved into the summary ("A guard in NestJS is a class annotated with @Injectable() that implements CanActivate ...", 6 messages left, `turns` still 5); question 6 ("And how do I make it apply to every route?") was searched as "How do I make a guard apply to every route in NestJS?" and left the summary as it was (the one older turn was under the threshold). `ollama ps` afterwards lists `qwen3:8b` (CONTEXT 4096) and `bge-m3` only: the summary call evicted nothing.
- **Self-review (code-reviewer)**: 0 blocking, 1 should-fix, 3 nits, all fixed. The checkpoint pool now checks a connection on checkout (`check`, `min_size=1`): without the check, after Postgres killed the pool's backends the next reads failed with 503 (`test_a_pool_whose_connections_were_killed_serves_the_next_read` fails without it, passes with it). The summarizer also drops its result when a batch message is no longer in the state; the lock test polls the waiter count instead of sleeping; ARCHITECTURE and RUNBOOK name the right lock holder and the log class. Gate after the fixes: ruff, format, mypy clean, 2613 passed.
