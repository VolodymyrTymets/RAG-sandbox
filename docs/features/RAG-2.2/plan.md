# RAG-2.2 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr - 2026-12-08

Signing also approves: (a) adding `pgvector` as a runtime dependency (rule C2; the maintainer already said yes in the
planning round); (b) updating the expectations of `tests/unit/test_initial_revision.py` and
`tests/integration/db/test_db_migrations.py` for a second revision. The old tests assume `0001_init` is the only
revision, so a new table makes them fail. Nothing is removed or loosened: the same checks run per revision, and each
changed line carries `# WHY: RAG-2.2 second revision`.

Review change (PR #6, maintainer comment): the model takes the column length from `VECTOR_DIMENSION` with
`get_settings().vector_dimension` instead of the constant `EMBEDDING_DIMENSION` this plan describes; the frozen revision
still writes 1024. `api/app/config.py` is therefore not edited. ADR-112 records it.

Pattern followed: `api/app/models/file.py` (model, FK with `RESTRICT`, index declared after the class, `IdMixin` and
`SoftDeleteMixin`), `api/migrations/versions/0001_init.py` (frozen revision, names written out, rollback note) and
`tests/integration/db/test_db_file_models.py` (real Postgres). Departure: timestamps are `created_at` and `updated_at`,
not the mixin's `createdAt`, because new tables are snake_case (`.claude/rules/api-conventions.md`, rule 5).
Branch: `feat/RAG-2.2-documents-chunks`.

## Contract changes
- data: two new tables, `documents` and `chunks`, in revision `0002_documents_chunks` (additive; existing databases
  run `alembic upgrade head`, no reset). Rollback `downgrade -1` drops both tables and the ingested rows in them.
- boundary: none. No route or schema changes, so `api/openapi.json` (protected, generated) is not regenerated;
  `tests/unit/test_openapi_stale.py` in the unit gate shows it is still current.
- dependency: `pgvector` (runtime), added with `uv --directory api add pgvector`; `uv.lock` is changed by uv only.

## Requirements (ordered, one commit each, the gate is green after each)

### R1 — Spike: does `VECTOR` work through SQLAlchemy and asyncpg? (S)
- files: `api/pyproject.toml` and `api/uv.lock` (uv), `api/tests/integration/db/test_db_vector_type.py` (new)
- layer: tests and dependency only; no app code
- test: on the test database the test creates a throwaway table with a `VECTOR(3)` column through the async engine
  (inside the test, dropped after), inserts one value and reads it back; it reflects the table with `inspect` (the way `alembic check` does, which runs with
  `compare_type=True`) and asserts the reflected type is `VECTOR` of dimension 3; it also asserts how a wrong-length value fails with
  `pytest.raises(<observed type>, match=...)`, which decides the exception R3 expects (AC7). Before it, read the installed
  `pgvector.sqlalchemy` source (rule D4) and check for `py.typed` for mypy
- executed how: `uv --directory api run pytest -m db tests/integration/db/test_db_vector_type.py`, then `mypy`. If the
  package has no types, a typed stub goes in `api/stubs/` (as for aiokafka), never a `type: ignore` (rule S3)
- risk: this is the riskiest unknown, so it goes first; if it fails, stop and report (B4)

### R2 — Models and revision `0002_documents_chunks` (L)
One commit: models without a revision make `alembic check` red, so they land together.
- files: `api/app/models/document.py` (new: `Document`), `api/app/models/chunk.py` (new: `Chunk`, module constant
  `EMBEDDING_DIMENSION = 1024`, index `chunks_embedding_idx` declared after the class), `api/app/models/__init__.py`
  (export both), `api/migrations/versions/0002_documents_chunks.py` (new, frozen: imports nothing from `app`,
  dimension written as `1024`, docstring with the rollback note), `tests/unit/test_initial_revision.py` (compare `0001`
  with the models minus `documents` and `chunks`; head is now `0002`, root stays `0001`),
  `tests/integration/db/test_db_migrations.py` (expected objects per revision; head is `0002`; one new test, below),
  `api/app/config.py` (the comment on `vector_dimension` only, line 150)
- layer: model and migration. Attributes `doc_metadata` and `chunk_metadata` map to the column `metadata`, because
  `metadata` is reserved on a declarative class. The dimension is a constant, not read from settings at import: a
  settings read in a model module would be a new pattern (it builds the cached settings on import)
- test: `tests/unit/test_document_models.py` (new): snake_case names, `EMBEDDING_DIMENSION` equals
  `Settings.model_fields["vector_dimension"].default` (not the environment) and the revision's `1024`, index is `hnsw` with `vector_cosine_ops`, both FKs
  `RESTRICT`, column name `metadata`; `tests/unit/test_revision_documents_chunks.py` (new): renders
  `0001_init:0002_documents_chunks` offline and compares tables, columns, PKs, indexes, FKs with the 2.2 models;
  downgrade drops the two tables and nothing else. The model tests are written first and fail, then pass. On real
  Postgres the existing tests prove upgrade and `alembic check` clean (AC5). They only downgrade to `base`, so a new
  test in `test_db_migrations.py` is the AC2 evidence: upgrade to head, insert an `Account`, `downgrade 0001_init`,
  assert `documents` and `chunks` are gone, `schema_objects` equals the `0001` set and the row is still there, then
  upgrade to head again and run `command.check`
- executed how: `uv --directory api run pytest -m db tests/integration/db/test_db_migrations.py` (a fresh container)
- risk: model and revision disagree on a name (caught by `alembic check` and the offline comparison)

### R3 — Insert and similarity query on real Postgres (S)
- files: `tests/integration/db/test_db_chunk_models.py` (new; no app code)
- layer: tests
- test: one document and three chunks with one-hot 1024-length vectors; query
  `select(Chunk).where(Chunk.deleted.is_(False)).order_by(Chunk.embedding.cosine_distance(query)).limit(2)` returns B
  first and never a soft-deleted chunk (AC3); a child chunk with `parent_id` and both `metadata` values round-trip
  (AC4); under `SET LOCAL enable_seqscan = off`, `EXPLAIN` names `chunks_embedding_idx` (AC6); 1023- and 1025-length
  embeddings (parametrized, with `ids=`) sent as a raw SQL literal (`'[...]'::vector`) are refused by Postgres, so the
  database is what refuses them, not the client type (AC7); a chunk with a `parent_id` that does not exist raises
  `IntegrityError` (edge case)
- executed how: `uv --directory api run pytest -m db tests/integration/db/test_db_chunk_models.py`. This is the
  "test chunk inserted and found by a similarity query" of the scope breakdown. The agent does not start the
  dev stack against the maintainer's persistent database while `0002` can still change in review (rule C4 spirit,
  T1): the PR body gives the maintainer `docker compose up -d --build`, `\d chunks`, and the way back
  (`uv --directory api run alembic downgrade 0001_init`, which drops the new tables). The boot path is executed by
  `pytest -m e2e` (`tests/e2e/test_docker_image.py::test_the_development_image_serves_health_after_it_migrated` builds
  the dev image, migrates a fresh Postgres through `0002` and serves). Only the maintainer's persistent dev volume is
  listed under "Not verified"
- risk: none beyond R1's

### R4 — Docs and ADR (S)
- files: `docs/decisions/ADR-112-pgvector-type-and-hnsw-index.md` (new: package choice, HNSW cosine with `m=16`,
  `ef_construction=64`, the dimension in two places and why the model uses a constant, NOT NULL embedding, metadata
  attribute names), `docs/DOMAIN_GLOSSARY.md` (Document and Chunk lose "planned", get `Document` / `Chunk`
  identifiers), `docs/ARCHITECTURE.md` (data truth lists documents and chunks; "Planned" drops "vector columns and
  indexes"), `api/app/models/__init__.py` docstring, `docs/features/RAG-2.2/spec.md` (tick ACs). `docs/RUNBOOK.md`
  only if the migration needs a step (expected: none)
- layer: docs
- test: none; the check is the glossary terms matching the class names
- executed how: not applicable; the ADR and glossary are read against the merged code

## Verification and evidence
- After each requirement and at the end: `uv --directory api run ruff check .`, `ruff format --check .`, `mypy`,
  `pytest -m "not db and not redis"`; then `pytest -m db` and `pytest -m e2e`.
- Evidence for the PR: R1 the round trip; R2 the model tests failing then passing, `alembic check` and up/down/up
  output; R3 the query result and the `EXPLAIN` line.
- Not verified, stated in the PR: recall quality of the index (no real embeddings yet, first measured in 3.4 and 5.3);
  the memory figures below; the scope breakdown row, which the maintainer ticks.

## Docs to update in this PR
- [x] docs/features/RAG-2.2/spec.md (acceptance criteria checked off)
- [x] docs/ARCHITECTURE.md (documents and chunks in Postgres; planned list)
- [x] docs/DOMAIN_GLOSSARY.md (Document, Chunk)
- [x] docs/decisions/ADR-112 (new dependency and the settled index type)

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| `VECTOR` through SQLAlchemy + asyncpg needs a codec, or `pgvector` ships no types for mypy strict | R2 and R3 stall | R1, first |
| Dimension lives in two places (the model constant and `1024` in the frozen revision) | `alembic check` fails if one changes alone | R2 unit test ties both to `Settings` default; ADR-112 says a change needs a new revision and re-embedding. `VECTOR_DIMENSION` then only configures what the embedder expects |
| Memory (P4): estimate, not measured. About 4 KB per vector, so a few thousand chunks is tens of MB for the table and a similar amount for the HNSW index | negligible next to the 0.8 GiB stack and Ollama's 5.8 GB | measure `pg_total_relation_size('chunks')` after 3.4 and add it to ADR-112's follow-up |
| `config.py` says the vector columns "take their size from" `vector_dimension` | the comment becomes stale | R2 updates that comment to name the constant (E2) |

## Assumptions
- `embedding` is NOT NULL; `documents.content_hash` and `source_path` exist now so 3.5 needs no revision (spec open
  questions 3 and 4, for the human to confirm when signing).
- Soft delete (`deleted`) on both tables, rule 4; no partial index, the query filters the flag.
- Complexity: R1 S, R2 L, R3 S, R4 S. One PR, one requirement (the ticket), opened as a draft.
