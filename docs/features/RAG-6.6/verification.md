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
