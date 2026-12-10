# ADR-117 — Stream the chat answer as server-sent events from `POST /chat/stream`

- **Date:** 2026-12-09
- **Status:** accepted; amended by ADR-124 (the turn is stored, and `done` carries `session_id`)
- **Deciders:** maintainer
- **Ticket:** RAG-4.2

## Context
Task 4.2 asks for the chat API: retrieve, build a prompt, ask qwen3:8b, and send the tokens as they are generated. The repo had no streaming
route. The chat tables exist (ADR-113) but 4.4 stores conversations and 4.3 lists sources, so this task is the bare pipeline. It is also the
simple baseline that run 0 of the evaluation (5.6) measures, so its settings are frozen (non-negotiable P2).

## Decision
- **`POST /api/v1/chat/stream`**, body `{"question"}` (trimmed, 1 to 2000 characters), any signed-in account (`current_account`). POST keeps the
  question out of URLs and access logs (rule D8). The web client (4.6) reads the stream with `fetch`, because `EventSource` cannot POST.
- **Events** (FastAPI's `fastapi.sse`, `response_class=EventSourceResponse`): `token` `{"text"}` many times, then `done` `{}`; or `token`s and one
  `error` `{"code"}`. Clients ignore unknown events: 4.3 will add `sources`. The `text` values joined are the answer.
- **Retrieval is a dependency, not part of the generator.** An exception in a dependency is a plain 503 before the stream starts. An exception inside the
  SSE generator, after the 200, only breaks the connection (measured in the R0 spike), so the generator catches the one failure it can report, the model
  being down, and sends an `error` event. No new error code: `SERVICE_UNAVAILABLE` (ADR-110) is reused. Down means: the embedding call failing with a `DEPENDENCY_ERRORS` error (ADR-110), the chat model likewise, or Postgres refusing or losing a connection
  (`OperationalError`, `InterfaceError`, `OSError`, `TimeoutError`; not every `SQLAlchemyError`). Anything else, such as an embedding whose length differs from `VECTOR_DIMENSION`
  or a missing table, is a configuration bug and stays a 500.
- **`RetrievalService` owns a short session per search** (it takes the `async_sessionmaker`, not an `AsyncSession`), and the route does not depend on
  `get_session`. A request session lives until the stream ends, so it would hold a pooled connection for the whole generation. This departs from "a service is
  a class over an `AsyncSession`" (`api-conventions.md` 2), as `HealthService` does (ADR-110); the service only reads, so nothing needs a commit.
- **Retrieval:** embed the question with bge-m3, take the `RETRIEVAL_TOP_K` (default 5, the recall@5 of 5.3) nearest live chunks of live documents by cosine
  distance (`<=>`, the HNSW operator class of ADR-112), ties broken by id. 3.6 will expose the same service as an endpoint.
- **Prompt:** one system message (answer only from the numbered context, otherwise reply "not found in the docs") and the question as the human message
  (`app/services/chat_prompt.py`). With no chunk at all the answer is the fixed "not found in the docs" and the model is not called (P3, empty case); a model that says nothing also ends as that text, never as a blank answer.
  A weak match is 4.5.
- **qwen3 reasoning is off** (`ChatOllama(reasoning=False)`): with it on, the model streams its thinking first and the first visible token comes late.
- **Frozen baseline settings (P2):** the prompt wording, `RETRIEVAL_TOP_K=5`, reasoning off, qwen3:8b and bge-m3 as in ADR-105. Change one of them only as its own eval run.
- **Stateless:** nothing is written to the chat tables until 4.4.
- No dependency is added (rule C2): `langchain-core` is imported directly but already comes with `langchain-ollama` (ADR-110).

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| `GET` with the question in the query and `EventSource` | the question lands in URLs and access logs; the client needs `fetch` anyway for the Bearer header |
| WebSocket | a second protocol and auth path for a one-way stream |
| Plain streamed text, no events | no place for `done`, `error` or 4.3's `sources` |
| Retrieval inside the generator | a down Ollama would be an `error` event after a 200, not a 503 |
| Retrieval on the request session | holds a connection for the whole answer (measured: the session closes only after the stream ends) |
| A LangChain chain (LCEL) | hides the steps this project exists to show (goal 1) |
| Reasoning on, thinking stripped | the user waits through the thinking for nothing |

## Consequences
- Run on the dev stack with 12 scratch chunks from the real corpus: first token 1.95 s, 298 token events up to `done` at 19.07 s; an off-topic question answered
  "not found in the docs" (the model followed the prompt, which is not a guarantee: 4.5). Disconnecting stops Ollama's generation (its log shows the request cancelled).
- Memory (P4): the `api` container stays near 120 MiB before and during a stream. On the host Ollama holds qwen3:8b (5.6 GB) and bge-m3 (0.7 GB) together, about 6.3 GB.
- Accepted cost: an exception that is not a dependency failure, raised after the first event, breaks the connection (logged by the server); the client sees a truncated stream with no `done`.
- Accepted cost: the response has no response model, because FastAPI sets none for SSE routes; `tests/unit/test_response_models.py` lists the route in `STREAM_ROUTES` (approved by the maintainer).
- Accepted cost: the answer quality on the whole corpus is unmeasured until 3.3 to 3.4 fill `chunks`.
- Follow-ups: sources event (4.3), storing turns (4.4), a relevance threshold (4.5), the chat page (4.6).

## Revisit when
The chat stores history (4.4) and needs the request session again, or Langfuse (5.5) needs callbacks on the model.
