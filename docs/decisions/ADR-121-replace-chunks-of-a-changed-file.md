# ADR-121 — Replace the chunks of a changed file: soft-delete the old ones, triggered by the content hash only

- **Date:** 2026-12-10
- **Status:** accepted
- **Deciders:** maintainer
- **Ticket:** RAG-3.5

## Context
Since RAG-3.4 a stored file is left alone, whatever hash its event carries (ADR-120), so a changed file keeps its old
chunks. A chat answer may cite a chunk, and the foreign key refuses to delete a cited one (ADR-113). The HNSW index is
not partial (ADR-112), so a soft-deleted vector stays in it.

## Decision
- **A changed file is replaced.** When the event's `content_hash` differs from the stored one, the file is read, chunked
  and embedded as a new one, and `DocumentStore.save` replaces it in one transaction: the `documents` row keeps its id
  and gets the new hash and title, its live chunks are flagged `deleted`, the new ones are inserted.
- **The document row is locked** (`SELECT ... FOR UPDATE`) while it is replaced, so two writers of one file (a Kafka
  rebalance, a consumer run by hand beside the service) cannot both leave live chunks.
- **Soft delete, not delete** (maintainer's choice, 2026-12-10), as every table does; citations stay valid.
- **Only the content hash triggers it** (maintainer's choice, 2026-12-10). A change of `CHUNK_SIZE`, `CHUNK_OVERLAP` or
  the embedding model still needs the corpus tables cleared by hand.
- **A soft-deleted document is never revived or changed** by an event. `save` over one raises `IntegrityError` (the
  unique index on `source_path`); that is a bug in the caller and is deliberately not mapped to a skip.
- **Old events cannot bring an old version back:** the consumer refuses a file whose sha256 differs from the event
  (ADR-118), so replaying the topic only ever applies the file as it is now.
- Unchanged from ADR-120: what is embedded, batching, the failure rules. A new version that cannot be ingested leaves
  the old one searchable.

This supersedes "a stored file is left alone" of ADR-120.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| Hard-delete the old chunks | needs an exception to soft delete, and the foreign key blocks a cited chunk |
| Hard-delete uncited chunks, soft-delete cited ones | two paths for one operation |
| Also re-ingest when the chunk settings or model change | needs the settings recorded per document; the 193 stored ones have none |
| A new document row per version | `source_path` is unique, and sources would need a version to point at |

## Consequences
- Accepted cost: soft-deleted vectors stay in the HNSW index, and an old version is often a near copy of the new one.
  After many versions of one file a search could return fewer than `RETRIEVAL_TOP_K` live chunks. **Before freezing an
  eval baseline on a database where files were replaced, clear the corpus tables and ingest again** (P2).
- Accepted cost: soft-deleted rows add table and index size, about 14 KB per chunk (ADR-120: 92 MB for 6489). No new
  service or model (P4).
- Accepted cost: a file removed or renamed in the corpus sends no event, so its old document stays searchable.

## Revisit when
Measured recall suffers from the soft-deleted vectors, chunk trees arrive (`parent_id`, 6.8), or removed files have to
leave the index.
