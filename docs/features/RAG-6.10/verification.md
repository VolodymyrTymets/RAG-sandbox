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
