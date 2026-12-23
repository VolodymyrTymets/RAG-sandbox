# RAG-6.9 — verification

Run on 2026-12-20 on the development machine (16 GB), host Ollama 0.40.24, dev stack (193 live documents, 6489 live chunks).

## R0: experiment before code
- **Locating chunks:** an exact substring search missed 2270 of 6489 chunks (35%), because the chunker strips line indentation. Ignoring
  whitespace on both sides: **0 not located**, 31 files over 40,000 characters included. The gate was 2%.
- **Loop of 100 chunks** (context call, then embedding, same request body as `core/context_model.py`, stack up): 100 × HTTP 200, `done_reason`
  `stop`. Warm call median 4.0 s, mean 4.12 s, max 6.6 s; embedding 0.12 s, so the prompt prefix survives the interleaving. First call of a
  window 14 to 75 s (2,000 to 11,200 prompt tokens). 40,000 characters was at most 11,251 tokens in the sample, under `num_ctx` 16384.
- **Estimate for one build:** 9.6 hours (238 windows). The gate was 14 hours.
- **Contexts read (20):** specific to their chunk and right about the file. One held a stray non-English word.
- **Memory, the one surprise:** swap grew from 3.5 GB to 14.0 GB. The model server's prompt cache reached 8086 MiB beside the model (footprint
  15.1 GB). Fixed by unloading the model when the window changes (ADR-146); after it the server logs `cache state: 0 prompts, 0.000 MiB`.

## Live checks
| Check | Result |
|-------|--------|
| migration on the dev database | `alembic_version` = `0006_chunk_contexts`; `\d chunk_contexts` shows the columns, both indexes and the FK |
| AC1: chunk ids of the 5 RAG-3.6 questions in `vector`, `hybrid`, `hybrid` + self-query, before and after, setting off | identical |
| AC5: `--build-contextual-chunks` with `num_ctx` patched to 512 | exit 1, `ai/agents.md: Ollama refused the prompt (HTTP 400): it does not fit num_ctx=512`; no cache file written |
| AC8: search with `RETRIEVAL_CONTEXTUAL=true` and no rows | 503 `ServiceUnavailableError`; log `chunks without a context: run ...--build-contextual-chunks` |
| AC3: the build killed after 200 s, started again, killed after 150 s | first: 29 rows, 40 cached; second: 73 rows, 73 cache lines, all distinct (the 11 cached ones were not written again) |

## Tests and static checks
| Command | Output |
|---------|--------|
| `uv --directory api run mypy` | `Success: no issues found in 392 source files` |
| `uv --directory api run ruff check .` | `All checks passed!` |
| `uv --directory api run ruff format --check .` | `396 files already formatted` |
| `TEST_REDIS_URL= uv --directory api run pytest` | `2267 passed` |

`TEST_REDIS_URL=` because the local test env file points at `localhost:6379`, where nothing runs (RUNBOOK).

## Review
`code-reviewer` on the diff: 0 blocking, 1 should-fix, 3 nits, all four fixed (`num_ctx` and `num_predict` in the cache key and the run settings; a
400 of the unload call is no longer read as a long prompt; the corpus path check of the consumer; a test of the default keyword statement). The key
changed, so the rows of the earlier live runs were soft-deleted; after it the AC5 check gave the same result and a short build wrote 11 contexts.

## Full build and wiring (2026-12-23)
- **Full build:** run by the maintainer; afterwards the dev database holds 6489 live `chunk_contexts` rows and 0 live chunks without one (the 73 rows of the earlier test runs are soft-deleted); the cache holds 6556 distinct keys.
- **Search with `RETRIEVAL_CONTEXTUAL=true`** (hybrid, real data, `RetrievalService` called from a one-off container): results are chunks with their own text and distance, and the order differs from the setting off (the query on a guard for a WebSocket gateway now returns `websockets/gateways.md`). The off-topic question still has every distance above 0.55.
- **Eval wiring run:** `RETRIEVAL_CONTEXTUAL=true uv --directory api run --group eval pytest tests/eval/test_eval_search.py` → `1 passed in 1039.33s`. The eval's own database was filled from the cache in about 9 minutes with `0 contexts written by the model, 6489 from the cache`; the header reads `retrieval vector · no reranker · contextual (prompt 1)`; nothing was written to `scores.json`. The scores it printed (recall@5 0.8750, MRR@5 0.7146) are **one run on `vector` mode and are not a result**: the comparison is RAG-6.9.a.

## Not verified
- A chat question through the running API with the setting on (search was called as a service, not over HTTP).
- The real duration of the full build (done by the maintainer; not timed here).
- Retrieval quality: RAG-6.9.a.
