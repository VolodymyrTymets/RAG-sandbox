# RAG-6.11 — GraphRAG: Neo4j and entity extraction

Task 6.11 of the scope breakdown ("GraphRAG", done when "Neo4j added to docker-compose; entity extraction step"). Measuring it is 6.11.a, a separate ticket.

## Problem
A search matches a question to chunks by embedding distance and words. A question that names a thing (a decorator, a module, a pipe) cannot reach a chunk
that discusses it under another name, or one page away. GraphRAG extracts the entities of each chunk and their relations into a graph, so a question's
entities can lead to the chunks that mention them, or their neighbours. The corpus is the NestJS docs (193 files, 6,489 chunks).

## Goal / business value
Goal 1 (learn each technique: the graph, its extraction and its traversal are written by hand, no GraphRAG library) and goal 2 (a measured technique, compared
with hybrid by 6.11.a). Local only (P1): `qwen3:8b` extracts, Neo4j runs in the compose stack.

## Decided with the maintainer (2026-12-24)
- Scope is **build and search**: the Neo4j service, the build command and an off-by-default search leg. Measuring is 6.11.a.
- The **official `neo4j` Python driver** is added as a runtime dependency (rule C2 approved).

## Scope
- in: a `neo4j` service in `docker-compose.yml` behind the compose profile `graph` (as Langfuse's `tracing`, P4); `--build-graph` (extract entities and relations per live chunk with `qwen3:8b`, cache them on disk, write them
  to Neo4j); `RETRIEVAL_GRAPH` (off by default): the question's entities, found by the same model, lead to chunks through the graph, fused with the question's ranking
  by reciprocal rank fusion; eval recording of the setting; docs and an ADR.
- **out (explicit):** measuring it (6.11.a); making it a default; community detection, graph summaries or any Microsoft-style GraphRAG; a graph library
  (LangChain `GraphCypherQAChain`, `neo4j-graphrag`); Cypher written by the model; entity resolution beyond normalising names; changing `chunks`, the golden
  dataset, run 0 or `RETRIEVAL_MAX_DISTANCE`; the chat prompt or sources; running together with multi-query, HyDE or self-query; Neo4j in production, or a Neo4j service in CI (the tests use a disposable container pinned to the compose tag).

## Acceptance criteria
- [x] AC1 With `RETRIEVAL_GRAPH=false` (default) the search returns the same chunk ids as before the change on the 5 RAG-3.6 sample questions, in `vector`, `hybrid` and hybrid with self-query; no Neo4j connection is opened and `/health` does not probe it.
- [x] AC2 `docker compose --profile graph up -d neo4j` starts it healthy with heap and page cache capped, its password from a git-ignored env file, and usage reporting off; a plain `docker compose up -d --build` starts no Neo4j, and the API, worker and `ingest` never need it while the setting is off.
- [ ] AC3 `--build-graph` writes, for every live chunk without a graph entry, its entities and relations to Neo4j; a second run changes nothing and calls no model.
- [ ] AC4 The extraction is cached in a git-ignored file keyed by model, prompt version, `num_predict`, retry temperature and seed, and chunk text hash; a build with a warm cache calls no model, and a build stopped midway resumes where it stopped.
- [x] AC5 A blank or schema-invalid reply is a failure and is retried once at a fixed non-zero temperature and seed; a reply that is valid with `entities: []` is a stored empty entry. A chunk still failing exits 1 naming its file and chunk index, nothing written for it; with `--skip-failed` it gets an explicit `failed` marker in the cache, each is printed with the count and the exit is 1. The eval's cache-only build accepts a marker, counts it and records the count (`graph_failed_chunks`); never silent (D5).
- [ ] AC6 With the setting on, the question's entities are extracted by the model (one call per search), matched to graph entities by normalised name, and the chunks that mention them or their neighbours at one relation are one extra ranking, ordered by matched-entity count, direct before neighbour, then cosine distance to the question, then `source_path` and `chunk_index` (never the random chunk id), fused with the question's.
- [x] AC7 The graph's chunk ids are cut to live chunks, in order, before fusion, so a dead chunk never takes a slot; each chunk kept carries its cosine distance to the question and its own text, so the chat's 0.55 limit, prompt, sources, reranker and excerpt matching read what they read today (as ADR-146).
- [x] AC8 A question with no entity, or none found in the graph, searches as without the setting; a Neo4j or model that does not answer is a 503 with no fallback (ADR-135, ADR-143).
- [x] AC9 A soft-deleted chunk is never returned and never takes a slot, even when it ranks first in the graph or the Neo4j volume outlived a Postgres reset; `--build-graph` deletes the Neo4j nodes of chunks that are not live, their `RELATED` edges and entities left with no mention, and prints how many chunks; a live chunk absent from the graph is not an error but the build prints how many it lacks.
- [x] AC10 The setting is refused together with `RETRIEVAL_MULTI_QUERY`, `RETRIEVAL_HYDE` and `RETRIEVAL_SELF_QUERY` (one planning at a time), and `NEO4J_URI`, whenever set and whatever `RETRIEVAL_GRAPH` says, must be a local address (loopback, `host.docker.internal` or the compose service name, P1); with the setting on, or running `--build-graph`, `NEO4J_*` must be set.
- [x] AC11 An eval run records `graph`, its prompt version, its depth, the entity cap, `num_predict` and the failed-chunk count only when on; with it off `scores.json` and `baseline.json` keep their bytes and `test_baseline_frozen.py` passes.
- [x] AC12 No question, chunk text, entity list, model reply or Cypher text reaches a log line or an error chain (D8); only error classes are logged; the Neo4j password comes only from a git-ignored env file (A6), and Neo4j's usage reporting and the driver's telemetry are off (P1).

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| Same entity spelled two ways ("Guard", " guard ") | one node per lower-cased, trimmed, whitespace-collapsed name; "Guards" and "guard" stay two nodes (no stemming) | plan |
| Relation names an entity the chunk did not list | the relation is dropped, not the chunk | plan |
| A very common entity ("NestJS") mentioned by hundreds of chunks | an entity mentioned by more than `GRAPH_MAX_ENTITY_CHUNKS` (constant) chunks is not used for a search | plan; value set at the full-graph checkpoint of R3 from the 5 RAG-3.6 questions, never the golden dataset |
| A chunk changes (file re-ingested) | its old chunk is soft-deleted, the new one has no graph entry until the build runs again; the old chunk's `RELATED` edges are dropped by the reader's live-source check and the build deletes them | ADR-121 |
| Neo4j volume lost | the build is rebuilt from the cache with no model call | plan |
| The model lists no entity for a chunk | the chunk gets an empty entry, so it counts as built | plan |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Traversal depth | one relation (an entity, its direct neighbours); fixed in code, recorded in the run | no |
| 2 | Is a leg of the graph the right fusion, or should the graph replace a leg? | an extra ranking fused by RRF, as every planning technique (ADR-138) | no |
| 3 | Eval database for Neo4j | its own testcontainers Neo4j, built from the cache only, like 6.9 | no |
| 4 | Previous best to compare with in 6.11.a | hybrid (default stays `vector`; self-query is kept but off) | decided in 6.11.a |
