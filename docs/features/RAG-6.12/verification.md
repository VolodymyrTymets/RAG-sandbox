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
