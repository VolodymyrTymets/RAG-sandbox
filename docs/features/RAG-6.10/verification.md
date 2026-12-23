# RAG-6.10 — verification

## R0 — experiment before any code (2026-12-23)
Scripts are scratch files in the session scratchpad (`r0_handover.py`, `r0_cancel*.py`, `r0_grader.py`), run with `uv --directory api run python <script>`, so the
libraries are the locked ones: fastapi 0.162.0, starlette 1.10.0, langgraph 1.3.3, uvicorn 0.54.0, httpx 0.28.1, langchain-core 1.9.0, langchain-ollama 1.2.0,
pydantic 2.14.2, Python 3.14.6. Nothing under `api/` changed. `langgraph` was already locked (a dependency of `langchain`) and imports on 3.14.

### Mechanism checked against Context7 and by running it
- Per-run collaborators: `StateGraph(State, context_schema=Ctx)`, `graph.astream(..., context=Ctx(...))`, and `runtime: Runtime[Ctx]` as a node parameter. **`context` is used, not `config["configurable"]`.** A dependency-built object reached the node.
- Custom events: `get_stream_writer()` inside a node and `stream_mode="custom"`; only what the node writes comes out, the model calls of other nodes never do.
- `recursion_limit` counts supersteps (a limit of 7 stopped a one-node loop), is passed in the run config (not under `configurable`), and `GraphRecursionError` **is a `RecursionError`**, not an `AppError`.

### Hand-over (the riskiest unknown), dependency primes the stream and the SSE route reads the rest, real uvicorn
| Check | Result |
|-------|--------|
| all events arrive | 200, `text/event-stream`, 7 events: the first from the dependency, the last `done` |
| a node that fails before its first write | **503** from the dependency, no stream |
| the collaborator passed through `context` | reached the node (`"hi from context"`) |
| client disconnect, as first built (`aclosing`/`aclose` only) | **FAILED: the node ran to the end (50 tokens)**, `cancelled` never set, with or without priming, also with a shielded `aclose` |
| cause | Starlette cancels the response with an anyio scope, which re-cancels every `await`; LangGraph's cleanup of its node tasks is interrupted, so a running node is left running. In-process, outside a scope, closing or cancelling the stream does stop it. |
| **with a stop event in the context**, set synchronously in the dependency's cleanup, checked by the node between tokens | **stopped after 3 tokens**, the inner generator closed (`stopped_by_event: True`) |
| a detached pump task cancelled with a synchronous `task.cancel()` | also stops the node (7 tokens), kept as the alternative |

Consequence for the plan: ADR-117's "the model's stream is closed when the client leaves" would be **lost** by a plain graph stream (Ollama would keep generating for a client that
left, P4). R3 and R4 carry a `stop` event in the context: the route's or dependency's cleanup sets it (no `await`), and `generate` checks it between pieces of `stream_answer`
and closes the model's stream itself. A route test with a fake slow model proves it.

### Grader and reformulator on the real `qwen3:8b` (temperature 0, `reasoning=False`, structured output, one call per chunk set)
Chunks were cut from the local corpus; nothing left the machine. 12 cases, each twice (24 calls): 4 answerable questions with the source chunk plus 2 unrelated chunks (expect true),
the same 4 with 3 unrelated chunks (expect false), 4 not-answerable questions with 3 random chunks (expect false).
- **Unusable replies: 0 of 24.** Time: median 1.8 s per call, 3 to 4 s the first call of a prompt, 0.3 s when repeated (prompt cached), one cold start of 10.9 s.
- **18 of 24 as expected.** The 6 misses are 3 cases twice: two answerable questions whose source chunk was **rejected** (q026, q004: the chunk may not hold the whole answer, not read by a person) and one not-answerable question whose random chunks were **accepted** (q041). Repeats agree (temperature 0).
- Reformulator, 4 calls of 1.3 to 1.7 s: it gave a usable one-line query each time; one (q010) only swapped "Nest" for "NestJS". A weak rewording is why the loop ends as exhausted when a query repeats.
- `ollama ps`: one `qwen3:8b`, 5.6 GB, 100% GPU, context 4096; **no second model copy** (P4 holds).
- A false rejection turns an answerable question into "not found". Whether the grader helps is 6.10.a's measurement; the setting stays off by default.

### R0 gate
Not triggered: LangGraph imports on 3.14 with the locked versions, 0 unusable replies in 24, one model copy. The hand-over works with the stop event (above).

## R1 — dependency and settings
- `uv --directory api add langgraph`: `pyproject.toml` gained `langgraph>=1.3.3`; `git diff api/uv.lock` shows two added lines, both the project's own entry; no locked package changed version.
- `Settings()` printed: defaults `False 2`; with `CHAT_CORRECTIVE=true CHAT_CORRECTIVE_MAX_RETRIES=3` `True 3`; with `CHAT_CORRECTIVE_MAX_RETRIES=4` a validation error naming `chat_corrective_max_retries`.
- `uv --directory api run pytest -m "not db and not redis"`: 1802 passed. ruff check, ruff format --check, mypy clean.
- The two env example files carry the new commented defaults; the A6 hook refused to stage them, so they are left for the maintainer to commit.

## R2 — `ChunkGrader` and `QueryReformulator`
Unit tests (36): verdicts, dict replies, the prompt, the chunk limit, an empty search rejected with no model call, no model accepts everything, unusable reply raises at once with no retry, a repeated reformulation is returned and not raised, failures logged by class and never with the text.
Executed against the real `qwen3:8b` (`Settings(chat_corrective=True)`), question q021 of the golden dataset:
```
max_retries 2 | off-grader accepts: True
good set  -> True        (the source chunk and one other)
bad set   -> False       (an unrelated chunk)
empty set -> False       (no model call)
reformulated: breaking changes in mcp typescript sdk version 2 migration to nestjs
```

## R3 — the `graph/` package
Unit tests (`test_graph.py`, `test_graph_nodes.py`, layout test): AC2 (one search, one grade), AC3 (the second search uses the reformulation, the prompt holds only the second chunks), AC4 (exactly `max_retries + 1` searches, model not called, `ChunksEvent([], 3)` then `NOT_FOUND_TEXT`), AC5 (an empty search is rejected and the judge model is not called), AC7 (grader, reformulator, search and a model failing midway each end in `ServiceUnavailableError`), AC9 (the attempt counter ends the loop with no `GraphRecursionError`; a forced breach is an error with only the class name logged), AC11 (the rewriter runs once; the reformulator starts from the standalone form), a repeated query ends the loop, off-state equals today's chat, a silent model gives `NOT_FOUND_TEXT`, an abandoned turn stops the model and closes its stream. `uv --directory api run pytest -m "not db and not redis"`: 1867 passed; ruff, format, mypy clean.
Executed against the real `qwen3:8b`, the real `RetrievalService` and the compose stack's database (`rag`, 6489 chunks), `RETRIEVAL_MODE=vector`, corrective on, 2 retries:
```
Q: How can a guard be applied to a WebSocket gateway in NestJS?     (q039, a miss of run 0)
  searches: 1 | chunks: recipes/passport.md, security/rate-limiting.md, websockets/guards.md, security/authorization.md, websockets/gateways.md
  first token 11.0 s (cold start), total 16.9 s
  A: "In NestJS, a guard can be applied to a WebSocket gateway by using the `@UseGuards()` decorator on the gateway class or individual methods. However, ..."
Q: What is the best pizza topping?
  searches: 3 | chunks: []      (every search empty, so the grader was not asked; two reformulations)
  first token 2.7 s, total 2.7 s
  A: 'not found in the docs'
```
Note for the later PR: the maintainer's host `DATABASE_URL` points at `localhost:5432/poc`, another Postgres than the compose one (`127.0.0.1:3002/rag`); this check overrode it for the one run.

## Self-review of PR 1 (code-reviewer, 0 blocking, 5 should-fix, 4 nits), all addressed
- A turn abandoned before `generate` is now cut short: `retrieve`, `grade` and `reformulate` check `context.stop` and the turn ends as "not found", unread (test: the grader sets `stop` while it works, one search, no reformulation).
- The `finally` of `GraphBuilder.run` is tested directly: `aclose()` after the first token sets `stop` and closes the model's stream; a cancelled consumer still sets `stop`.
- The custom stream is narrowed to `ChunksEvent | TokenEvent` (anything else is logged by class and a 503); the stream is closed through `isinstance(events, AsyncGenerator)`, as `stream_answer` does, with no `getattr`.
- Tests: loops and ifs removed from test bodies, `is True` / `is False` for booleans, one `FakeStructuredModel` in `tests/utils/corrective.py`, the test-only `idle` property removed.
- The env examples name `CHAT_CORRECTIVE_MAX_RETRIES` and say the setting takes effect with PR 2 (edited in the working tree; staging them is refused by the A6 hook, so the maintainer commits them).
- Gate after the fixes: ruff check, ruff format --check, mypy clean; `uv --directory api run pytest -m "not db and not redis"`: 1869 passed. The real-model run was repeated (same result: 1 search and an answer from `websockets/guards.md`; 3 searches and "not found in the docs" for the pizza question, 4.2 s).
- Not fixed, for the maintainer: commit `453e437` ("add new env variables") has no Conventional Commits type or ticket ID (A5); it is the maintainer's commit and the history is not pushed, so rewording it is theirs to decide (A3).

## PR 2 — R4 route and wiring
- `uv --directory api run pytest -m "not db and not redis"`: 1880 passed (after R5). The chat stream and history tests (`test_http_chat_stream.py`, `test_http_chat_history.py`, `test_chat_service.py`) are unchanged and green through the graph (AC1). New `tests/integration/http/test_http_chat_corrective.py` (7 tests): a rejected search redone with the reformulation and stored with its chunk; a turn rejected until the retries end is "not found" with no source and no model call; the trace holds the attempts (2, and 3) and its steps in order; with the technique off the search is graded once and never reformulated; a chat model down before its first piece is a 503 with no stream and an `error` outcome in the trace (the ADR-117 refinement); a grader that cannot answer is a 503 and the question is not logged; a model failing after its first piece is a `token` then an `error` event. Every test replaces `get_chat_service`, `get_chunk_grader` and `get_query_reformulator` with `dependency_overrides`, so the override reaches the graph.
- The client-disconnect test of the old route (the model gate is never set) found a real gap: `stop` was only read between pieces, so a model slow between two pieces kept running. `generate` now races each piece against `stop` and waits for the cancelled piece before closing the stream (review: closing it while the task still ran raised `RuntimeError`, hidden in the route); `test_a_turn_abandoned_while_the_model_is_between_two_pieces_ends_and_closes_its_stream` (a gate never set) and `test_a_client_that_leaves_mid_answer_closes_the_model_stream` pass.
- Executed: the real app (`create_app`, real `qwen3:8b`, real `RetrievalService`, the compose database) over ASGI, same two questions with `CHAT_CORRECTIVE` on and off:
```
corrective=True  200 39.4 s (cold)  guard on a WebSocket gateway -> token, sources (5: recipes/passport.md, security/rate-limiting.md, websockets/guards.md, security/authorization.md, websockets/gateways.md), done
corrective=True  200  4.4 s         best pizza topping            -> "not found in the docs", sources [], done
corrective=False 200  7.5 s         guard on a WebSocket gateway -> the same event kinds and the same 5 sources
corrective=False 200  0.1 s         best pizza topping            -> "not found in the docs", sources [], done
```
  The answer text is sampled by the chat model and is not compared; the event sequence and the `sources` payload are the same with the setting on and off.

## PR 2 — R5 eval wiring
- `RunSettings` gains `corrective` and `corrective_max_retries`, written only when on (`test_eval_run_settings.py`, `test_run_settings.py`: run 0's values, the keys written and read back, a retry limit without the loop refused). `git diff --exit-code api/eval/` is clean; `test_baseline_frozen.py` and `test_committed_scores.py` pass unchanged (AC10).
- `ChatAnswerer` takes the graph, grader and reformulator; `test_answer_scorer.py` only changes its construction. One golden question through it on the dev stack: 5 chunks, not refused, an answer on the workflows engine's test setup. No eval run (6.10.a's).

## PR 2 — not verified
- A browser session through the Next.js client and a real client disconnect through uvicorn after this change (the disconnect is covered by the in-process real-socket test only).
- The Langfuse UI (the trace is checked through the in-memory tracer; the `attempts` metadata is set on the `retrieval` span but not read back from a running Langfuse).
- A LangChain-callback leak test with fake grader models (the plan's AC6 case): the grader's and reformulator's calls cannot reach the stream because only `generate` and `not_found` write to it; no test fires callbacks.
