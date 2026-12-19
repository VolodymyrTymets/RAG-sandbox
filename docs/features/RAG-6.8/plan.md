# RAG-6.8 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr · 2026-12-19

Pattern followed: `docs/features/RAG-6.7/plan.md` (MMR): one technique in its own folder under `api/app/services/retrievals/`, off by default,
recorded in `RunSettings`, measured by a separate ticket. It is a new **vector leg** of the first stage (`hybrid_search/vector.py`), not a new
stage. The command follows `app/cli/publish_corpus.py`. Branch: `feat/RAG-6.8-small-to-big`, from `main`.

## Why a table, not rows in `chunks`
Children in `chunks` would need a parent/child filter in every current query (vector, keyword, by id, sections, embeddings, the eval counts), with
AC1 and run 0 (P2) depending on none being missed, and they would add rows to the baseline's table and indexes. A table `chunk_children` leaves
all of that as it is. Cost: `chunks.parent_id` (2.2) stays unused.

## Why the child search is exact
The baseline vector search is exact: `chunks_embedding_idx` is never used (RAG-6.6 R0, ADR-143). The child search is exact too: every live child's
distance, grouped by parent, best child first. So it adds no HNSW index, no `ef_search` and no candidate setting, always gives `pool` distinct
parents, and 6.8.a measures one change.

## Contract changes
- boundary: none for clients; `api/openapi.json` unchanged. New command `python -m app.cli --build-child-chunks`.
- data: revision `0005_chunk_children`: `id`, `parent_id` (FK `chunks.id`, restrict), `chunk_index`, `content`, `embedding vector(1024)`,
  `deleted`, `created_at`; btree on `parent_id`, no vector index. Downgrade drops the table. No change to `chunks`.
  A child is live only while its parent and document are: every query joins them, so `DocumentStore` does not change.
- operations: the corpus reset in `docs/RUNBOOK.md` must truncate `chunk_children` too (the new FK makes the old line fail), and after a
  re-ingest `--build-child-chunks` runs again.
- config: `RETRIEVAL_SMALL_TO_BIG` (false), `CHILD_CHUNK_SIZE` (300),
  `CHILD_CHUNK_OVERLAP` (50, below the size). None in run 0's frozen list.
- internal: `HybridSearch` takes its vector leg as a parameter (default `VectorSearch`); `SearchFactory.create` and `RetrievalService` gain
  `small_to_big: bool = False`, passed by `from_settings`.
- memory (P4): no new model or service. Estimate 20,000 child vectors, 200 to 300 MB of Postgres volume; R0 measures it.

## Requirements (ordered, each independently verifiable)

### R0 — Experiment before code (S)
- files: `docs/features/RAG-6.8/verification.md`; a throwaway script in the scratchpad.
- executed how: on the dev database, `main` code: cut the live chunks at 300/50 and count children and sizes; embed a sample of 1,000 and
  extrapolate build time and table size; capture the `chunk_id` lists of the 5 RAG-3.6 sample questions (not the golden dataset) in all
  mode/rerank/planning/MMR combinations (AC1, the script of RAG-6.7). In a throwaway database with 20,000 rows: `EXPLAIN ANALYZE` of the grouped
  child statement and of the AC7 coverage query, and their times.
- gate: a build over 45 minutes, over 1 GB, or coverage query plus child search over 0.5 s: stop and report.

### R1 — Table and model (S)
- files: `api/migrations/versions/0005_chunk_children.py`, `api/app/models/embedding/chunk_child.py` (new), `api/app/models/__init__.py`, `models/embedding/chunk.py`
  (the `parent_id` comment: 6.8 does not fill it).
- layer: model, migration.
- test: `unit/test_revision_chunk_children.py` (offline SQL, as `test_revision_chunks_fts.py`), `integration/db/test_db_chunk_models.py` (a child
  round trip), `test_db_migrations.py` (up and down).
- executed how: migrate the dev database (boot of the `api` container); `\d chunk_children`.

### R2 — Cut and build (M)
- files: `api/app/services/embedding/child_chunks.py` (`ChildSplitter`, pure; `ChildChunkBuilder`: live chunks without a live child, embed in
  `EMBEDDING_BATCH_SIZE`, one transaction per batch of parents; its own sessions and commits, as `DocumentStore`, since a CLI has no route), `api/app/cli/build_child_chunks.py`, `app/cli/__init__.py`, `app/config.py`
  (the two child settings), the `.env` examples. Ollama or Postgres down: exit 1 naming the setting, as `consume_documents` does.
- layer: service, cli, config.
- test: `unit/test_child_splitter.py` (short chunk, heading-only piece, sizes); `integration/db/test_db_child_chunk_builder.py` (AC2, AC3,
  replaced file, failure leaves whole parents only); the CLI test beside the other commands; `test_config.py`.
- executed how: the real command on the dev database, twice; counts by SQL.

### R3 — The child search (M)
- files: `api/app/services/retrievals/small_to_big/__init__.py`, `child_search.py` (`ChildVectorSearch.rank`: live children of live chunks and
  documents, grouped by parent, ordered by the smallest child distance then parent id, limit `pool`; returns the parent's row with the parent's
  distance; section filter inside; the coverage check of AC7), `hybrid_search/{hybrid,factory}.py`, `retrievals/service.py`,
  `app/config.py` (`RETRIEVAL_SMALL_TO_BIG`).
- layer: service, config.
- test: `integration/db/test_db_child_search.py` (AC4 to AC8, section, ties by id); `test_db_retrieval_service.py` (AC1);
  `unit/test_feature_layout.py` stays green.
- executed how: rebuilt `api` image with it off: R0's id lists identical (AC1); on: `POST /api/v1/search` for the samples. Requests and
  responses, on and off, in `verification.md` (B5).

### R4 — Recording, eval wiring and live run (M)
- files: `api/app/schemas/eval/score_history.py` (`small_to_big`, `child_chunk_size`, `child_chunk_overlap`, only when on), `api/tests/utils/eval/run_settings.py`, `api/tests/eval/conftest.py` (with it on, build children in the eval database after ingestion).
- layer: schema, test utils.
- test: `test_eval_run_settings.py`, the schema tests; `test_committed_scores.py`, `test_baseline_file.py` pass on the real files (AC9).
- executed how: one-off `api` container with the setting on: search on and off, one covered and one off-topic chat question, time per search.
  Request and response in `verification.md`. The fixture is run once:
  `RETRIEVAL_SMALL_TO_BIG=true uv --directory api run --group eval pytest tests/eval/test_eval_search.py` (about 10 minutes plus the build). It
  only proves the wiring: its scores are not logged, not compared and not used to change anything; 6.8.a measures.

## Docs to update in this PR
- [ ] spec.md (criteria), verification.md
- [ ] docs/ARCHITECTURE.md (folder, table, command, flows 5 and 6), docs/DOMAIN_GLOSSARY.md (parent, child chunk; "Chunk" row)
- [ ] docs/decisions/ADR-145 (own table, `parent_id` stays empty, the revisit trigger of ADR-121; vector leg only; parent's distance; 503)
- [ ] docs/RUNBOOK.md (build, switch on, rerun after a changed file, `chunk_children` in the `truncate` line), docs/EVALUATION.md (built, not measured)
- [ ] `.claude/rules/api-project-structure.md` (`small_to_big/`); an ask-first path, the human confirms

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| Parents are ordered by their best child but judged by their own distance | the nearest parent may be missing from the list: more "not found" | R3: smallest distance on and off for the samples |
| The exact grouped scan over all children is slow | slower searches | R0: time on 20,000 rows |
| A changed file is ingested and the command is not rerun | every search is a 503 while the setting is on (chosen over silent gaps) | AC7 test; RUNBOOK |
| Moving the vector leg into a parameter disturbs hybrid | P2: previous best moves | R3 id lists (AC1) |
| Sharpening on a 300-character child adds nothing for bge-m3 | technique dropped in 6.8.a | measured there |

## Assumptions
- Children are cut from `chunks.content` with `RecursiveCharacterTextSplitter` (already a dependency); only the child's text is embedded (ADR-120).
- Children of a soft-deleted parent are left in place and filtered out by the join (soft delete, ADR-121).
- The child settings are read at build time and not stored per row: another size means emptying the table by hand (RUNBOOK), as for `CHUNK_SIZE`.
- 6.8.a decides which previous best it runs on.
