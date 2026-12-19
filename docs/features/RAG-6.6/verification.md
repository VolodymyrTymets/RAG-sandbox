# RAG-6.6 — verification

## R0 — experiment before any code (2026-12-19)
Code: `origin/main` at `54032f7`, `api` image rebuilt from it, 6489 live chunks, nothing ingested during the ticket's runs.

**The "before" for AC1:** `search(q, 5)` for the 5 RAG-3.6 questions in 12 combinations of mode, multi-query, rerank and HyDE (fakes for the expander, reranker
and passage), with the script of `docs/features/RAG-6.5.0/verification.md` extended by HyDE. The 8 HyDE-off lists equal those recorded there.
sha256 of the output: `d1f3db11b8b6c01cf14733d4d85f3ce0dec035992c73556977d642a8fa1c4b22`.

**Section picks** (`qwen3:8b`, temperature 0, JSON-schema reply with an `enum`; 10 sample questions, none from the golden dataset):

| Question (shortened) | names only, `null` | names only, `"none"` | names and pages, `"none"` |
|---|---|---|---|
| what is a guard | fundamentals | fundamentals | fundamentals |
| exception filter changes the response | fundamentals | fundamentals | microservices |
| injection scopes | fundamentals | fundamentals | fundamentals |
| circular dependency | fundamentals | fundamentals | fundamentals |
| limit requests per minute | security | observability | security |
| pipe on a WebSocket gateway | websockets | websockets | websockets |
| GraphQL scalar | graphql | graphql | graphql |
| consume from RabbitMQ | mcp | mcp | microservices |
| capital of France | fundamentals | none | none |
| what is NestJS | fundamentals | none | none |

- Every reply was in the list. `null` as an enum member was never chosen; the string `none` is.
- Names alone send too much to `fundamentals` and RabbitMQ to `mcp`. With pages, 8 of 10 are sensible (`guards.md` and `exception-filters.md` are root
  files, so the first two should be `none`). Maintainer's decision: names and pages. Read by hand, not a score.
- 0.5 to 0.7 s per call warm (3.9 to 5.3 s on a cold one). `ollama ps`: one `qwen3:8b` (5.6 GB), no second copy (P4).

**Filtered vector query** (`EXPLAIN ANALYZE`, dev database): the statement is an exact search (sequential or bitmap scan, then sort); the HNSW index
`chunks_embedding_idx` is not used, filtered or not, also with `enable_seqscan` and `enable_sort` off. `discover` (2 chunks) returns 2, `devtools` 20 of 20.
So a filter cannot make the result thin, and `hnsw.iterative_scan` is not set. (That the baseline search never uses the index is older than this ticket.)

Gate: passed.

## R1 to R3 — the default path (2026-12-19)
- After R1 and after R3, with the image rebuilt and `RETRIEVAL_SELF_QUERY` off: the R0 script's 60 lists are byte-identical to the "before" (AC1).
- R1: `hnsw.iterative_scan` is not set (R0). The filtered-section tests run on the exact scan the app's statement gets, so they show the filter, not an
  index scan.
- R2: the real `SectionExtractor` in the `api` container on the 10 R0 questions: guard, scopes, circular dependency → `fundamentals`; exception filter →
  `http`; rate limit → `security`; WebSocket pipe → `websockets`; scalar → `graphql`; RabbitMQ → `microservices`; France and "what is NestJS" → none.
  0.5 to 0.7 s warm, 7.6 s cold.
- R3: `search(q, 5)` on the 5 sample questions with self-query on, `vector` and `hybrid`: 0.6 to 0.8 s (9.6 s cold). A wrong pick is visible: for the
  guard question (`guards.md` is a root file) `fundamentals/provider-scopes.md` enters the top 5 and guard chunks drop out. Read, not scored (6.6.a).

## R4 — live on one-off containers (2026-12-19)
All with `RETRIEVAL_RERANK`, `RETRIEVAL_MULTI_QUERY`, `RETRIEVAL_HYDE` and `CHAT_QUERY_REWRITE` false, mode as the stack's env; signed in as a seeded client.

`POST /api/v1/search` `{"question": …, "top_k": 5}`, HTTP 200 each, top files with distance:

| Question | off (0.1 s) | on (0.6 to 1.6 s) |
|---|---|---|
| what is a guard | guards.md 0.297, passport 0.362, guards.md ×3 | provider-scopes 0.489, guards.md 0.297, provider-scopes 0.496, passport 0.362, guards.md 0.385 |
| WebSocket pipe | websockets/pipes.md 0.35, realtime-chat 0.364, adapter ×2, fastapi 0.382 | websockets/pipes.md 0.35, adapter ×2, realtime-chat 0.364, websockets/pipes.md 0.392 |

`POST /api/v1/chat/stream`, self-query on:
- "What is the capital city of France?": `not found in the docs`, `sources` `[]`, `done`.
- "How do I apply a pipe to a WebSocket gateway?": answered with `@UsePipes()`; sources from `websockets/pipes.md`, `websockets/adapter.md`,
  `tutorials/realtime-chat.md`; `done`.

AC7, `OLLAMA_LLM` on a dead port: `POST /api/v1/search` answers 503 `{"error":{"code":"SERVICE_UNAVAILABLE","message":"Service unavailable","details":[]}}`;
the log says `self-query: the chat model is down: ConnectError`. No sample question text in the logs of the self-query containers (searched).
AC8, `RETRIEVAL_HYDE` and `RETRIEVAL_SELF_QUERY` both true: boot fails, `retrieval_hyde and retrieval_self_query cannot both be on: switch one off`.
`ollama ps`: one `qwen3:8b` (5.6 GB), one `bge-m3` (P4).

## Self-review and final checks
`code-reviewer`: 0 blocking. Fixed: self-query embedded the question a second time (a `QueryVector` with no vector now reuses the question's, so
`SelfQueryPlanning` takes no `embed`, unlike the plan's signature); a folder named `none` is no longer offered as a section.
After the fix: `ruff check`, `ruff format --check` (359 files), `mypy` (355 files) clean; `TEST_REDIS_URL= uv --directory api run pytest`: 2122 passed.
A plain `pytest` fails here on the Redis tests only as far as seen: the test env points at Redis on localhost:6379, which is not running (RUNBOOK).
Image rebuilt: the R0 lists are identical, and the live `/search` with self-query on gives the same top 5 for the WebSocket question as in R4.
`api/eval`, `openapi.json`, `uv.lock` and `pyproject.toml` are unchanged.

## Not verified
- No eval run: whether self-query helps is 6.6.a's measurement. The eval fixtures were not run.
- Reranking with self-query ran with a fake reranker only, not the real cross-encoder.

## PR 43 review: `SectionsExtractor`
The section listing and `group_pages` moved from `RetrievalService` and `SelfQueryPlanning` into `self_query/sections_extractor.py`, which takes
the session factory; the planner gets it injected (this replaces the injected callable of the plan). One test added: sections that cannot be read
are a 503.
`ruff check`, `ruff format --check` (360 files), `mypy` (356 files) clean; `TEST_REDIS_URL= uv --directory api run pytest`: 2124 passed.
Image rebuilt: with self-query on, `POST /search` for the WebSocket pipe question gives 200 and the same top 5 as before; the default-path
chunk lists are identical to `main`'s.
