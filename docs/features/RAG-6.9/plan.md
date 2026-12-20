# RAG-6.9 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr · 2026-12-20

Pattern followed: `docs/features/RAG-6.8/plan.md` and ADR-145 (small-to-big): a side table built by a CLI command, a search that replaces a leg of
the first stage, off by default, recorded in `RunSettings`, measured by a separate ticket. Branch: `feat/RAG-6.9-contextual-retrieval`, from `main`.

## Measured while planning (2026-12-20, 12 calls, host Ollama, `qwen3:8b`)
- First call of a file (the prompt is read): 24 s at 3.4k tokens, 45 s at 7.3k, 116 s at 15.8k. Later calls of the same file: 3 to 7 s.
- Loaded model: 6.2 GB at `num_ctx` 8192, 7.4 GB at 16384, 9.8 GB at 32768.
- A prompt over `num_ctx` is cut without an error (the start is dropped). With `truncate: false` Ollama 0.40.24 answers 400 instead.
- 193 files, median 14k characters, 90th percentile 60k, largest 250k; 6,489 chunks. Estimate for one build: 8 to 9 hours.

## Design
- **Context window:** the prompt holds the file, or, above 40,000 characters, the fixed consecutive 40,000-character window of it that holds the
  chunk's first character; `num_ctx` 16384, `num_predict` 150, temperature 0. Fixed windows keep the prompt prefix, so Ollama reuses it across
  chunks.
- **Locating:** places are computed for every chunk of a file from `chunk_index` 0, those with a row included, before any model call, so a resumed
  build and a whole one agree. Each chunk is searched forward from the previous place by its first 200 characters, else its first line; not found
  keeps the previous place. The build prints how many were not located.
- **No silent cut (AC5):** the writer posts to Ollama's `/api/chat` with `httpx` from a new client, `app/core/context_model.py` (beside `core/rerank.py`, `OLLAMA_*` address), sending `think: false` (as the chat's `reasoning=False`, ADR-117; part of the prompt version) and `truncate: false`, which
  `ChatOllama` does not offer. A 400 stops the build with the file path.
- **Empty reply:** a blank answer is retried once, then the build exits 1 naming the file; no row and no cache line is written for that chunk.
- **Memory (added after R0, P4):** the builder unloads the model when the window changes, which frees the server's prompt cache (up to 8 GB).
- **Cache:** `api/assets/contexts/contexts.jsonl` (git-ignored), appended per context, keyed by sha256 of model, prompt version, window size, window start, file
  content hash and chunk text. No chunk id, so the eval's fresh database hits it.
- **Table `chunk_contexts`:** `chunk_id` (FK `chunks.id`, restrict; unique among live rows), `context`, `content` (context, blank line, chunk
  text), `embedding vector(1024)`, `content_tsv` (computed from `content`, `english`, GIN), `deleted`, `created_at`. No vector index: exact search.
- **Search:** results are rows of `chunks` with `chunks.content` and the chunk's own distance, so prompt, sources, reranker, MMR, excerpt matching
  and the 0.55 limit read what they read today. Only the order comes from the contextual text.

## Contract changes
- Clients: none; `api/openapi.json` unchanged. New command `--build-contextual-chunks`, run on the host (it needs the corpus folder).
- Data: revision `0006_chunk_contexts`; downgrade drops the table. No change to `chunks`. Corpus reset in the RUNBOOK truncates it too.
- Config: `RETRIEVAL_CONTEXTUAL` (false). Window, `num_ctx` and prompt are constants in code, part of the cache key.
- `scores.json`: `contextual`, `context_prompt` (the prompt version), `context_window` and `context_num_ctx`, written only when on. They are constants in
  code, not settings, because a cached context is only valid for the values it was written with (ADR-146).
- Internal: `HybridSearch` takes its keyword statement as a parameter; `SearchFactory` and `RetrievalService` gain `contextual`.
- Memory (P4): no new model or service. The build holds `qwen3:8b` at 7.4 GB plus `bge-m3` (about 1.2 GB); stop other heavy processes.

## Requirements (ordered, each independently verifiable)

### R0 — Experiment before code (S)
- files: `docs/features/RAG-6.9/verification.md`; throwaway scripts in the scratchpad.
- executed how: the R2 loop, with the same request body, on 100 chunks (context call, then embedding, in that order, Docker stack up): time per call and swap; `prompt_eval_count` of
  the windows with the fewest characters per token, with no 400; share of chunks located; read 20 contexts. Capture on `main` the chunk-id lists of the 5 RAG-3.6 sample questions (not the golden dataset) for AC1,
  in `vector`, `hybrid`, and `hybrid` with self-query; R3 compares all three.
- gate: over 2% of chunks not located, estimate over 14 hours, a window that does not fit, warm timing that does not survive the interleaved embeddings, or contexts that are mostly generic or wrong: stop and report.

### R1 — Table and model (S)
- files: `api/migrations/versions/0006_chunk_contexts.py`, `api/app/models/embedding/chunk_context.py`, `api/app/models/__init__.py`.
- test: `unit/test_revision_chunk_contexts.py` (offline SQL), `integration/db/test_db_chunk_models.py`, `test_db_migrations.py` (up and down).
- executed how: migrate the dev database; `\d chunk_contexts`.

### R2 — Write contexts and build (M)
- files: `api/app/core/context_model.py`, `api/app/services/embedding/context_writer.py` (window, prompt, model call), `context_cache.py`, `contextual_chunks.py` (builder: live
  chunks without a live row, by document and `chunk_index`; its own short sessions, as `ChildChunkBuilder`), `api/app/cli/build_contextual_chunks.py`,
  `app/cli/__init__.py`. `app/core/llm.py` and the chat's calls are unchanged.
- Ollama or Postgres down, or a changed file: exit 1 naming the setting or the path.
- test: unit for the window (a chunk across an edge), the locating (a first line repeated earlier; a build resumed in the middle of a file over
  40,000 characters gives the same windows and keys as a whole one), the cache (torn last line ignored) and the writer with a mocked transport
  (`think: false` and `truncate: false` sent; 400 stops; AC5); `integration/db/test_db_contextual_builder.py` (AC2 to AC4, and
  a model answering blank twice: exit 1 naming the path, no row, no cache line; a cache-only build with one entry missing: fails naming `--build-contextual-chunks`, no model call; fake models); the CLI test beside the others; `forbid_cloud_tracing` covered as in the child command.
- executed how: the real command on the dev database, stopped after some rows and started again; one call through `context_model.py` with a
  prompt over `num_ctx`, its 400 and the exit-1 line recorded.

### R3 — The contextual search (M)
- files: `api/app/services/retrievals/contextual_retrieval/__init__.py`, `search.py` (vector ranking, keyword statement, coverage check),
  `hybrid_search/{hybrid,factory}.py`, `retrievals/service.py`, `app/config.py` (setting, refusal with small-to-big), `.env` examples.
- test: `integration/db/test_db_contextual_search.py` (AC6 to AC8, section filter, ties by id), `test_db_retrieval_service.py` (AC1),
  `test_config.py` (AC9), `unit/test_feature_layout.py` stays green.
- executed how: after the full build, rebuilt `api` image: off, R0's id lists identical; on, `POST /api/v1/search` and one covered and one
  off-topic chat question. Requests and responses in `verification.md` (B5).

### R4 — Eval recording, docs, full build (M)
- files: `api/app/schemas/eval/score_history.py`, `api/tests/utils/eval/run_settings.py`, `api/tests/eval/conftest.py` (build after ingestion when on, from the
  cache only: a miss fails the run at once and names the build command, so an eval never writes contexts itself).
- test: `test_eval_run_settings.py`, the schema tests; `test_committed_scores.py`, `test_baseline_file.py` on the real files (AC10).
- executed how: the full build on the dev database (overnight, in the background; it starts after R3's tests and image build, so they do not share memory with it), then
  `RETRIEVAL_CONTEXTUAL=true uv --directory api run --group eval pytest tests/eval/test_eval_search.py` once, to prove the wiring; its scores are
  not logged, compared or used to change anything. 6.9.a measures.

## Docs to update in this PR
- [ ] spec.md (criteria), verification.md
- [ ] docs/ARCHITECTURE.md (folder, table, command, flows 5 and 6, the Ollama boundary row, "Where data truth lives"), docs/DOMAIN_GLOSSARY.md (context, contextual chunk)
- [ ] docs/decisions/ADR-146 (side table, window, cache, direct Ollama call and its place in `core/`, cache-only eval, original text and distance returned)
- [ ] docs/RUNBOOK.md (build, time, resume, rerun after a changed file, truncate line), docs/EVALUATION.md (built, not measured)
- [ ] `.claude/rules/api-project-structure.md` (`contextual_retrieval/`); an ask-first path, the human confirms

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| The build takes far longer than 9 hours, or the machine swaps | days lost | R0 timing; the build resumes |
| `qwen3:8b` writes generic or wrong contexts | technique fails for a reason the eval cannot show | R0: read 20 |
| A large file is seen only in part, without its title | weaker contexts for long files | R0 reads contexts from them |
| Order from context, "not found" judged on the original distance | more refusals in the chat | R3: smallest distance on and off |
| Moving the keyword statement into a parameter disturbs hybrid | P2: previous best moves | R3 id lists (AC1) |
| The cache is lost or the prompt changes | another 9 hours | cache outside the database; version in the key |

## Assumptions
- Only `qwen3:8b` writes contexts; only new rows are embedded, with `bge-m3`.
- Rows of soft-deleted chunks stay and are filtered by the join (ADR-121).
