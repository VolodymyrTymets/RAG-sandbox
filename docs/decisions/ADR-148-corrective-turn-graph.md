# ADR-148 — The chat turn is a LangGraph graph with a corrective loop, in its own `app/graph/` package

- **Date:** 2026-12-23
- **Status:** accepted; the checkpointer rejected below was built in RAG-6.12 (ADR-150), around this graph, which is unchanged
- **Deciders:** maintainer (instructions of 2026-12-23; signed plan of RAG-6.10)
- **Ticket:** RAG-6.10

## Context
The chat retrieves once and answers from whatever came back, as long as the nearest chunk is within `RETRIEVAL_MAX_DISTANCE` (ADR-123). A search can return chunks that pass the limit and still do not answer the question. Task 6.10 of the scope breakdown asks for corrective RAG on LangGraph. The maintainer's guide (chapter 3) lays such a graph out as `state.py`, `nodes.py` and `graph.py`.

## Decision
- **LangGraph is the chat turn, always.** No setting switches LangGraph itself. `CHAT_CORRECTIVE` (default off) and `CHAT_CORRECTIVE_MAX_RETRIES` (default 2, 1 to 3) switch only the corrective behaviour: with it off the grader has no model, accepts every search and allows no retry, so a turn is `rewrite`, `retrieve`, `grade`, `generate`, which is the chat as it was. `langgraph` 1.3.3 was already locked as a dependency of `langchain`; it is now a direct dependency (rule C2 approved).
- **Steps:** `rewrite` (the query rewriting of RAG-6.4, ADR-139), `retrieve` (`ChatService.retrieve`, so every kept search setting applies: `RETRIEVAL_MODE`, self-query, reranking), `grade`, `reformulate`, `generate`, `not_found`. After `grade`: accepted, answer; rejected with retries left, reformulate; else `not_found` (P3). A reformulation that repeats a query already tried ends the loop as `not_found`. The techniques EVALUATION.md marks dropped are not steps.
- **One call grades the whole set**, not one call per chunk: the set is what the model would answer from, the answered turn keeps its `top_k` chunks untrimmed (ADR-123), and one call per attempt costs less on 16 GB (P4). An empty search is rejected without a model call.
- **A new top-level package `app/graph/`** (`state.py`, `nodes.py`, `graph.py`; classes `RagNodes` and `GraphBuilder`), following the guide. This is a deliberate exception to rules 1 and 2 of `.claude/rules/api-project-structure.md` (a new module goes in its feature's folder; no business rule outside one), chosen by the maintainer. It is listed in rule 6 and checked by its own layout test, not by `TOP_LEVEL_MODULES`, which describes packages split by feature. The grader and the reformulator stay in `services/retrievals/corrective/` (ADR-141: one folder per technique, named after its task) behind `Protocol`s, as the query rewriter does.
- **The compiled graph holds no collaborator.** Each run is given a `TurnContext` (the request's `ChatService`, grader, reformulator, an observer and a `stop` event) through LangGraph's `context`, because those objects are built per request and the chat tests replace them with `dependency_overrides`.
- **Only `generate` and `not_found` write to the stream** (`get_stream_writer`, `stream_mode="custom"`), so the grader's and reformulator's model calls never reach the client. `generate` iterates `ChatService.stream_answer`, so its safeguards (empty pieces dropped, a silent model gives the fixed text, a lost model is `ServiceUnavailableError`) stay. `stream_mode="messages"` was not used: it carries every chat-model call of every step and bypasses those safeguards.
- **A client that leaves must stop the model.** Measured in R0: under Starlette's anyio cancellation a plain graph stream keeps its running step running (the cancelled scope interrupts LangGraph's cleanup), so Ollama would keep generating. `GraphBuilder.run` sets `context.stop` in its `finally` without an `await`, and `generate` checks it between pieces and closes the model's stream itself.
- **The attempt counter ends the loop; `recursion_limit` is a backstop.** `GraphRecursionError` is a `RecursionError`, so reaching it is logged by class name and raised as `ServiceUnavailableError`, never turned into "not found": it would mean a bug, not a refusal.
- **The route keeps the framing and starts the graph in a dependency.** `chat_turn` (`routers/chat.py`) starts `GraphBuilder.run`, waits for the chunks and the first token, and only then does the response begin, so a failure before the first token stays a 503 (ADR-117). **This refines ADR-117:** a chat model that is down before its first token is now a 503 for every request, with the setting off too; it was a 200 and an `error` event. A failure after the first token is still an `error` event. History, `sources` and `done` are unchanged. A `TraceObserver` reports the steps to the trace, in the order of RAG-5.5, with the number of searches as metadata of `retrieval`.
- **Stopping the model.** Besides the `stop` event checked by `generate`, each piece is raced against it, because a model slow between two pieces would otherwise keep Ollama generating; the stop wins a tie.
- **The eval answers through the graph.** `ChatAnswerer` takes the graph, grader and reformulator as required arguments (no second path), so run 0's series answers through the graph with the loop off; `RunSettings` records `corrective` and `corrective_max_retries` only when on, so `scores.json` and `baseline.json` keep their bytes.
- **No fallback.** A grader or reformulator that cannot answer, or whose reply is unusable, is `...Unavailable` at once (no retry, as `QueryRewriter` and `QueryExpander`), and the chat maps it to a 503.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| A hand-built loop with no dependency | the task's done criterion is "LangGraph added to the backend", and the graph is the thing being learned (goal 1) |
| A tool-calling agent | unbounded latency and hard to compare on an 8B local model (P4, goal 2) |
| Grading each chunk and dropping the rejected | changes the chunks of an answered turn (ADR-123) and costs one call per chunk |
| The graph inside `app/services/chat/graph/` | would need no exception, but the maintainer chose the layout of the guide |
| The Postgres checkpointer of chapter 3 | new tables, `langgraph-checkpoint-postgres` and a psycopg driver beside asyncpg (C2), and it duplicates the stored chat history; its own decision if wanted |
| `stream_mode="messages"` filtered by node name | bypasses `stream_answer`'s safeguards, see above |

## Consequences
- Positive: the loop's steps and joins are explicit and tested one by one; each kept technique still switches by its own setting.
- Accepted cost: one more call to the local chat model per attempt (about 1.8 s median measured, R0), a worse answer when the 8B grader wrongly rejects (2 of 4 good sets in R0: measured properly by RAG-6.10.a), a top-level package outside the feature folders.
- Follow-ups: RAG-6.10.a measures the technique (retrieval-only run and one full run with answer scores).

## Revisit when
A second graph or an agent is built, or the checkpointer is wanted.

**Measured (RAG-6.10.a, 2026-12-23):** hybrid through the turn graph, with the loop on against off, 3 retrieval-only runs each (the chunks the loop ends with): recall@5 0.8667 against 0.8667, MRR@5 0.6624 against 0.6611 (spread 0.0250 each). Dropped by the rule of the spec: no gain beyond the spread; the setting stays, off. One full run each: no answer score down by more than 0.05, the same 4 refused cases. See `docs/features/RAG-6.10.a/verification.md`.
