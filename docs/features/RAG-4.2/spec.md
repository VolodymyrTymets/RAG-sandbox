# RAG-4.2 — Chat API: retrieve → prompt → qwen3:8b, streamed (SSE)

## Problem
A signed-in account cannot ask a question yet. The corpus tables, the chat tables, the Ollama clients and the sign-in
exist (RAG-2.2, 2.3, 1.5, 2.6), but no route turns a question into an answer. The scope breakdown says "Tokens arrive as
they are generated".

## Goal / business value
Ranked goal 1 (learn RAG): the simple baseline pipeline, written by hand so each step is visible: embed the question,
find the nearest chunks, build a prompt, stream the model's answer. It is also run 0 of the evaluation (5.6), so
its settings (top-k, prompt, model options) are fixed in one place and recorded (non-negotiable P2).

## Scope
- in: `POST /api/v1/chat/stream` for any signed-in account; a retrieval service (embed the question with bge-m3,
  top-k by cosine distance over live chunks); a prompt builder; a chat service that streams qwen3:8b tokens; an SSE
  event contract (`token`, `done`, `error`); setting `RETRIEVAL_TOP_K` (default 5); the chat model with reasoning off;
  ADR-117; docs; `api/openapi.json`.
- **out (explicit):** saving sessions, messages or sources (4.4, tables from ADR-113 stay unwritten); a `sources`
  event or any source list in the stream (4.3); a relevance threshold and the "not found in the docs" decision on
  weak matches (4.5); the chat page (4.6); the Kafka consumer, chunking and embedding of the corpus (3.3 to 3.5);
  a separate vector search endpoint (3.6); conversation history in the prompt; cancel or retry endpoints;
  rate limits; Langfuse traces (5.5); any change to `client/`.

## Acceptance criteria
- [ ] AC1 Given a valid access token and a question, when `POST /api/v1/chat/stream` is called, then the response is
      `200 text/event-stream` and the first `token` event reaches the client before the model has finished (tokens arrive as generated).
- [ ] AC2 The events are `token` `{"text"}` (one or more), then exactly one `done` `{}`. Joined, the `text` values are the answer.
- [ ] AC3 The prompt holds the question and the retrieved chunks' text, and tells the model to answer only from them
      and otherwise say "not found in the docs".
- [ ] AC4 Retrieval returns the `RETRIEVAL_TOP_K` nearest live chunks by cosine distance; soft-deleted chunks are never returned.
- [ ] AC5 When retrieval finds no chunk, the stream is one `token` with the fixed text "not found in the docs",
      then `done`; the model is not called (P3 for the empty case).
- [ ] AC6 No token: 401. An empty or over-long question: 422 in the standard error shape. Neither opens a stream.
- [ ] AC7 Ollama (embeddings) down before the stream starts: 503 `SERVICE_UNAVAILABLE`. The model failing after
      the stream started: an `error` event `{"code": "SERVICE_UNAVAILABLE"}` and the stream ends; no `done`.
- [ ] AC8 The question, chunk text and answer appear in no log line (D8).
- [ ] AC9 The model is built with reasoning off, so no thinking text reaches the client.
- [ ] AC10 A client that disconnects stops the generation (the model stream is closed).

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| Question is whitespace only | 422 | assumption (trimmed, 1 to 2000 characters) |
| `chunks` empty (today: 3.3 to 3.4 not built) | AC5: not found, no model call | assumption |
| Model returns an empty chunk (stream keep-alive) | skipped, no empty `token` event | assumption |
| Client disconnects mid-answer | generation stops, nothing is logged but the class of the cancellation | AC10 |
| Two questions at once | independent; no shared state in the service | design |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | 3.6 (vector search) is not built; does 4.2 own a minimal retrieval? | Yes: `RetrievalService.search`, which 3.6 later exposes as an endpoint without changing it | yes |
| 2 | Is the chat stateless until 4.4? | Yes: no rows written | no |
| 3 | POST or GET? | POST, so the question stays out of URLs and access logs (D8); the client in 4.6 reads the stream with `fetch`, not `EventSource` | no |
| 4 | Who may ask? | Any signed-in account (`current_account`), admin and client alike | no |
| 5 | Top-k | 5, matching the recall@5 of 5.3 | no |
| 6 | How is it run end to end while `chunks` is empty? | A scratch script (not committed) embeds a few NestJS passages with bge-m3 into the dev database; the real corpus run stays "Not verified" until 3.4 | yes |
