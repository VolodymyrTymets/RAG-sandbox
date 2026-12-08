# RAG-2.2 — Schema: documents and chunks (vector(1024), metadata jsonb, parent_id, vector index)

## Problem
The database has accounts and files but nowhere to put the corpus. Ingestion (Phase 3) and search (3.6) need a
`Document` (one Markdown file of the corpus) and its `Chunk`s (a piece with its embedding, source file and heading
path), and a vector index so a similarity query is fast. Nothing of this exists: the `vector` extension is installed
(`0001_init`) but no column uses it.

## Goal / business value
Ranked goal 1 (learn and practise RAG): the tables every later technique reads. `parent_id` is there for 6.8
(parent document / small-to-big), `metadata` for 6.6 (filters). Non-negotiables P1 to P4 are untouched; P4 memory cost
is stated in the plan.

## Scope
- in: tables `documents` and `chunks` (snake_case, rule 5 of `api-conventions.md`); `chunks.embedding vector(1024)`
  with an HNSW index on cosine distance; `metadata jsonb` on both; `chunks.parent_id` self reference; soft delete;
  new Alembic revision `0002` (ADR-111: every schema change from now on is a new revision); SQLAlchemy models;
  the `pgvector` Python package as a runtime dependency (approved by the maintainer); tests on real Postgres; docs and
  an ADR.
- **out (explicit):** any ingestion, chunking or embedding code (3.2 to 3.5); a search service, route or repository
  (3.6); chat tables (2.3); a full-text index (6.1); a GIN index on `metadata` (6.6); filling `parent_id` (6.8);
  seeding documents (3.x); editing `0001_init` (ADR-111 says no); any `client/` change.

## Acceptance criteria
- [x] AC1 Given an empty Postgres, when the migrations run to head, then tables `documents` and `chunks` exist,
      `chunks.embedding` is `vector(1024)`, and the HNSW index `chunks_embedding_idx` uses `vector_cosine_ops`.
- [x] AC2 Given that database, when the migrations step down to `0001_init` and up to head again, then both succeed
      and the 2.1 tables are untouched.
- [x] AC3 Given one document and three chunks with known embeddings, when a cosine-distance query for a vector close to
      chunk B runs, then chunk B comes first, and a chunk with `deleted = true` never appears.
- [x] AC4 A chunk with `parent_id` pointing at another chunk is stored and read back; `metadata` round-trips as JSON on
      both tables.
- [x] AC5 `alembic check` finds no difference between the models and the database at head.
- [x] AC6 With sequential scans disabled, `EXPLAIN` of the similarity query uses `chunks_embedding_idx` (the index is
      usable, not only present).
- [x] AC7 An embedding of the wrong length, sent as a raw SQL literal, is rejected by the database itself.
- [ ] AC8 All checks of the command map pass for `api/` (ruff check, ruff format --check, mypy, unit, db, e2e). Run here: all pass except 5 e2e/db tests that need Redis on `localhost:6379`, which is not running (they fail the same way without this change).

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| Soft-deleted chunk | Excluded: the query filters `deleted` (rule 4); the index is not partial | convention |
| Embedding with 1023 or 1025 values | Postgres refuses the insert | AC7 |
| Chunk whose `parent_id` is missing | Foreign key refuses it (`RESTRICT`, like the rest of the schema) | assumption |
| `VECTOR_DIMENSION` set to another value | The column stays 1024 (a constant in the model, written out in the revision). A different dimension needs a new revision and re-embedding | stated in ADR-112 |
| Existing local databases | `alembic upgrade head` adds the tables; no reset needed (additive revision) | ADR-111 |
| Downgrade past `0002` | Drops both tables and their rows; ingested chunks are gone and must be re-ingested | stated in the revision docstring |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Vector type | `pgvector` package, `VECTOR` type (answered: yes, add the dependency) | answered |
| 2 | Index type | HNSW, `vector_cosine_ops`, pgvector defaults `m=16`, `ef_construction=64` (answered: HNSW) | answered |
| 3 | `chunks.embedding` nullable? | NOT NULL: 3.4 stores a chunk with its embedding in one step | Yes, at approval |
| 4 | Columns of `documents` | `source_path` (unique, relative to the corpus), `title`, `content_hash` (sha256 hex, for 3.5), `metadata`; no full text (the file stays in the corpus folder) | Yes, at approval |
| 5 | Heading path and chunk order | heading path inside `chunks.metadata`; an integer `chunk_index`; no unique constraint on `(document_id, chunk_index)` | No |
| 6 | Where does `parent_id` point | at `chunks.id` (self reference), nullable | No |
