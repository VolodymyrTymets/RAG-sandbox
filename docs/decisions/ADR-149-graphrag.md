# ADR-149 — GraphRAG: a knowledge graph in Neo4j, built from entities the local model extracts, as one fused ranking

- **Date:** 2026-12-24
- **Status:** accepted
- **Deciders:** maintainer (signed plan of RAG-6.11: build and search, official driver, own extraction)
- **Ticket:** RAG-6.11

## Context
The search so far ranks chunks by what they say. A question can name a concept that a chunk relates to another one without sharing its words. GraphRAG
keeps those relations: the entities of each chunk and the links between them.

## Decision
- **Neo4j holds a derived index** of the live chunks, rebuilt from an on-disk cache. Postgres stays the source of truth. Nodes `(:Chunk {id})` and `(:Entity {name})` with
  unique constraints; edges `MENTIONS` and `RELATED {label, chunk_id}`. A chunk's node, entities and edges are written in one transaction, so the `Chunk`
  node is what marks the chunk as built, and a write that fails partway leaves nothing.
- **`qwen3:8b` extracts, one call per chunk**: at most 8 entity names and 5 relations, `num_predict` 350, at temperature 0; a reply that cannot be read
  is asked once more at a fixed non-zero temperature and seed. No library and no second model (P4).
  The prompt without a cap took 28 s a chunk and once never ended; the slim one took 11 to 13 s (R0, `docs/features/RAG-6.11/verification.md`).
- **The names are normalised, not stemmed**: lower-cased and one-spaced. "guards" and "guard" stay two entities. A question's entities go through the same function.
- **The search is one extra ranking.** `GraphRagPlanning` gets the question's entities (one model call), reads from Neo4j the chunks that mention a
  matched entity (direct) or an entity one relation away (neighbour), and fuses that ranking with the question's by reciprocal rank fusion.
  An entity mentioned by more than `GRAPH_MAX_ENTITY_CHUNKS` chunks is not followed.
- **All model and Neo4j work happens before the Postgres session opens**, in `queries()`; `merge()` uses Postgres only. It keeps the chunks that are live
  (chunk and document), drops a neighbour whose relation was written from a chunk that is not, and cuts to the pool.
- **A chunk id is never a tie-break.** Ids are random `uuid4`s, so a fresh eval database would order ties differently. Equal tiers go by distance to the
  question, file and chunk index; equal fused scores by the place in the question's ranking, then in the graph's. `HybridSearch.fuse` is not used
  for this leg and is not changed. End-to-end determinism across databases holds in `vector` mode; hybrid's own first stage breaks ties by id.
- **A model or a Neo4j that does not answer is a 503**, with no fallback (P2, ADR-135). The log names the class of an error, never the question, a
  chunk or a Cypher statement; the driver's own logger is pinned to WARNING because at DEBUG it writes statements and parameters.
- **The driver is the official `neo4j` package** (approved under C2), created once by whoever owns it and closed by the same owner. Telemetry is off.
- **Compose profile `graph`**, with `neo4j:5.26-community`, heap 512 MB and page cache 256 MB (about 0.8 GB resident, P4). A plain `docker compose up` starts none of it. Its login is in a git-ignored `.env.neo4j`.
- **`NEO4J_URI` must be local whenever it is set**, as `RERANK_URL` (P1).
- **The eval starts its own Neo4j** and builds it from the cache only, failing on a miss; a chunk marked failed is accepted and counted. It can never reach the development graph.
- **Off by default** (`RETRIEVAL_GRAPH`), refused with multi-query, HyDE and self-query. The prompt, depth (1) and entity cap are constants, recorded with every run (`graph_*`), not settings.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| A graph library (LangChain graph transformers, LlamaIndex, Microsoft GraphRAG) | hides the technique (goal 1); a plain extraction fits the pattern of 6.9 |
| Entities only, no relations | the maintainer wants relations; entities-only was 3.8 s a chunk against 11 s (R0) |
| Entities of the question by string match in the question | misses names the docs write differently |
| Two relations deep | the recall is paid for in noise; not tried |
| Neo4j always on | about 0.8 GB for a technique that is off |
| Writing the graph during ingestion | hours added to the consumer |

## Consequences
- A first build takes about 21 hours of the local model; the entity cache is per machine.
- A changed file needs `--build-graph` again; until then a search ignores what Postgres no longer holds and does not see the new chunks in the graph.
- With the setting on a search costs one more model call (about 1 s) and one Neo4j read.
- The graph has no source of truth of its own: dropping the volume and building from the cache takes minutes.

## Revisit when
The chunking or the extraction prompt changes (the cache key changes with the prompt version), or a variant (another cap or depth, `vector` mode) is worth its own run.

**Measured (RAG-6.11.a, 2026-12-25):** hybrid + GraphRAG against hybrid, 3 runs each, retrieval only: recall@5 0.8333 against 0.8583 (spread 0.0250), MRR@5 0.5914 against 0.6631 (spread 0.0354). Dropped by the rule of the spec: the setting stays, off. See `docs/features/RAG-6.11.a/verification.md`.
