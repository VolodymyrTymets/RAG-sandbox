# RAG-6.1 — verification

Evidence per requirement. Tokens and passwords are `<redacted>` (public repo).

## R0 — keyword-query experiment (2026-12-17)

Question: does a keyword query find the chunks that vector search missed in run 0? Read the 8 missed golden cases (q005, q017,
q020, q022, q028, q030, q039, q040). This reads evaluation-set questions, so it tunes on the eval set (plan R0 caveat): the
follow-up eval run is read with that in mind.

How: the real `MarkdownChunker` (size 1000, overlap 200) over the 193 corpus files gave 6489 chunks, the same count as run 0. They
were loaded into a `TEMP` table in the dev Postgres (nothing persisted, no embeddings), and each question ran as
`to_tsvector('english', content) @@ query`, ranked by `ts_rank_cd`. A chunk is right when it has the case's `source_path` and
holds its excerpt (exact text, so a trimming difference could only hide a hit). The scripts are in the session scratchpad, not in the repo.

| Case | AND query (`plainto_tsquery`) matches | OR query matches | Rank of the right chunk, keyword leg alone |
|------|------|------|------|
| q005 | 0 | 2426 | 161 |
| q017 | 0 | 3781 | 119 |
| q020 | 0 | 3935 | 13 |
| q022 | 0 | 2060 | 7 |
| q028 | 0 | 2612 | 2 |
| q030 | 0 | 1457 | 414 |
| q039 | 0 | 1089 | 1 |
| q040 | 0 | 1993 | 3 |

Reading:
- The AND form matches no chunk for any of the 8, so assumption A5 (OR of the lexemes) holds.
- The OR leg alone puts the right chunk in the top 5 for 3 of 8 (q028, q039, q040) and in the top 20 for 5 of 8 (adds q022, q020). The other
  three (q005, q017, q030) rank at 119 to 414: the keyword leg will not rescue them.
- Gate ("noise or nothing for most: stop"): not met. Continue to R1.
- Most queries match thousands of chunks (a natural-language question shares common words with much of the corpus). `ts_rank_cd` has no
  IDF, which is the weakness ADR-134 names; RRF with the vector leg is what keeps this usable.

## R1 — full-text column and index (2026-12-17)

Static and tests (the real commands, `api/`):
- `uv --directory api run ruff check .` → `All checks passed!`; `ruff format --check .` → `301 files already formatted`; `mypy` → `Success: no issues found in 297 source files`.
- `pytest -m "not db and not redis"` → `1328 passed, 372 deselected`.
- `pytest tests/integration/db/test_db_migrations.py test_db_chunk_models.py test_db_document_store_service.py test_db_retrieval_service.py` → `48 passed` (real Postgres in a testcontainer; includes `alembic check` with no difference between the revision and the model, the upgrade over rows stored at 0003, the GIN index definition, and the step down to 0003 that keeps the rows).

Executed on the dev stack (`docker compose up -d --build api ingest`; the boot log shows `Running upgrade 0003_chat -> 0004_chunks_fts`). The
dev volume had no `rag` database (it held an older `poc` one), so an empty `rag` was created by hand; then `--publish-corpus` printed
`published 193 events to document.added` and the `ingest` service stored the corpus:

| Check | Result |
|-------|--------|
| `alembic_version` | `0004_chunks_fts` |
| chunks with `content_tsv IS NULL` | 0 (of 6489 live chunks, 193 documents; the same counts as run 0) |
| `pg_indexes` | `CREATE INDEX chunks_content_tsv_idx ON public.chunks USING gin (content_tsv)` |
| `EXPLAIN` of the OR query (seq scan disabled) | `Bitmap Index Scan on chunks_content_tsv_idx` |
| memory (P4) | index 2656 kB, table 9680 kB, `chunks` with indexes 98 MB (the HNSW index is most of it); no new service or model |
