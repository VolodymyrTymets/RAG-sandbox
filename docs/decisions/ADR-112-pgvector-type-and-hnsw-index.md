# ADR-112 — The `pgvector` type, an HNSW cosine index, and a fixed embedding length

- **Date:** 2026-12-08
- **Status:** accepted
- **Deciders:** maintainer
- **Ticket:** RAG-2.2

## Context
Chunks need a `vector(1024)` column and a fast nearest-neighbour query. SQLAlchemy has no such type, and the scope breakdown left the index type open (HNSW or IVFFlat). ADR-111 says every schema change from RAG-2.2 on is a new revision.

## Decision
- The runtime dependency `pgvector` (its `pgvector.sqlalchemy.VECTOR` type and `cosine_distance`) maps the column. It ships types and works through asyncpg without a connection hook; `tests/integration/db/test_db_vector_type.py` shows the round trip and reflection.
- `chunks.embedding` has an HNSW index on cosine distance (`vector_cosine_ops`, `m = 16`, `ef_construction = 64`, the pgvector defaults). It needs no training data, so it works on an empty table and after re-ingestion. The index is not partial: queries filter `deleted` themselves.
- The length 1024 (bge-m3, ADR-105) is the constant `EMBEDDING_DIMENSION` in `app/models/chunk.py` and is written out in `0002_documents_chunks`; a unit test keeps them equal and equal to the default of `VECTOR_DIMENSION`. The setting does not change the column. A different embedding model needs a new revision and a re-embedding.
- `chunks.embedding` is NOT NULL: a chunk is stored with its embedding (3.4). `documents.source_path` is unique and `content_hash` is stored for re-ingestion (3.5).
- On a declarative class `metadata` is the table registry, so the attributes are `doc_metadata` and `chunk_metadata`, mapped to the column `metadata`.
- The tables are snake_case and soft-deleted (`.claude/rules/api-conventions.md`). A soft-deleted document still holds its `source_path`.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| A custom SQLAlchemy type | code to maintain for what a small, typed package already does |
| IVFFlat | its lists are fixed from the rows present when it is built, so an index made before ingestion gives poor recall until it is rebuilt |
| Reading `Settings.vector_dimension` in the model | builds the cached settings while models are imported; a setting that disagrees with a frozen revision would break `alembic check` |

## Consequences
- Accepted cost: one more runtime dependency.
- Accepted cost, memory (P4), an estimate and not measured: a 1024-float vector is about 4 KB, so a few thousand chunks are tens of MB for the table and about as much for the HNSW index, small next to the stack in ADR-109.
- Follow-up: measure `pg_total_relation_size('chunks')` after ingestion (3.4) and recall with real embeddings (5.3); adjust `m`, `ef_construction` or `hnsw.ef_search` only by a measured run (P2).
- Rolling back `0002` deletes ingested rows; the corpus is ingested again.

## Revisit when
The embedding model changes, or measured recall or memory is not acceptable.
