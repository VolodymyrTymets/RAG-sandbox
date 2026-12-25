# RAG-6.11 — verification

## R0 — experiment before code (2026-12-24)
Host: 16 GB Mac, Ollama `qwen3:8b` (5.3 GB at context 4096), dev stack up. The scripts were throwaway, in the scratchpad (not in the repo).

### Extraction prompts, timing and replies
| Prompt | Chunks | Time per chunk | Full corpus | Replies |
|--------|--------|----------------|-------------|---------|
| first: all entities `{name, kind}` and relations, no cap | 37 of 100 | 28.3 s mean, 77 s max | about 51 h | all valid; chunk 38 (`tutorials/background-jobs.md`) never ended: 600 s timeout |
| slim A: at most 8 entity names, no relations, `num_predict` 200 | 20 | 3.8 s, 5.5 s max | 6.8 h | all valid |
| **slim B (chosen): at most 8 entity names, at most 5 relations, `num_predict` 350** | 100, then 60 again | 11.0 s, 13.9 s max | **19.9 h** | all valid; max 250 tokens, none at the cap; 6.9 entities and 5.0 relations per chunk; no chunk without an entity |

The chosen variant keeps relations (maintainer's decision, 2026-12-24); the time gate was raised from 12 to 24 h. The chunk that hung with no cap finished in 11 s with the cap.

Findings carried into R2:
- 22 of 100 chunks have a relation naming an entity that is not in that chunk's entity list: such relations are dropped (planned).
- The most common entity is "nestjs" (15 of 100 chunks); "appmodule" and "nestfactory" follow (5 each). The entity cap (`GRAPH_MAX_ENTITY_CHUNKS`) is needed and is set at R3's full-graph checkpoint.
- The retry (non-zero temperature and seed) could not be tested on a failing reply: none failed. It stays in the plan as a guard.

### Host memory (P4)
First 100-chunk run, full stack up: swap used 2.2 GB, then 7.2 GB of 8 GB at the end (the system swap file also grew from 3 to 8 GB). After stopping `ingest` and `kafka` (about 700 MB), the 60-chunk re-run kept swap flat at 1.9 GB for 9 minutes and ended at 2.6 GB. The gate (swap growing) passes only with the other containers and heavy apps stopped. Neo4j (about 1 GB) is not included yet: R1 measures it. The long build should run with `ingest` and `kafka` stopped.

### Link rate on the 5 RAG-3.6 sample questions (hybrid top 20 each; not the golden dataset, P2)
Question entities come from one short model call; a chunk shares an entity when the lower-cased names are equal.

| # | Question entities | Chunks sharing one (of 20) | Expected file reached |
|---|-------------------|----------------------------|-----------------------|
| 1 guard | Guard, Request, Decorator, NestJS, Handling | 10 | yes (`guards.md`) |
| 2 exception filter | Exception Filter, Error Response, NestJS, Decorators, Filters | 4 | yes |
| 3 injection scopes | provider, injection scopes, NestJS documentation, decorators, modules | 4 | yes |
| 4 circular dependency | Circular dependency, Services, NestJS, Dependency injection, Modules | 10 | yes |
| 5 rate limiting | Rate Limiting, Request, Client, Minute, NestJS | 6 | no (known miss: not in the top 20) |

5 of 5 questions share an entity with some chunk (the gate stops at 0). Many matches are generic entities ("NestJS", "Request", "Decorators", "Modules"), which is why the cap matters. This is the sample's view only: the whole-graph link rate and the tie count are read at R3's checkpoint.

### AC1 baseline
`baseline_ids.json` holds the top-5 chunk ids of the 5 questions on `main` in `vector`, `hybrid` and `hybrid` with self-query (dev database, 6,489 live chunks). R4 compares with the setting off.

### Neo4j and driver facts (Context7, D4)
- Driver: `neo4j` 6.x supports Python 3.14; `telemetry_disabled=True` turns its telemetry off; `notifications_min_severity` and `notifications_disabled_categories` exist since driver 5.7 (server 5.7+).
- Server: `dbms.usage_report.enabled=false` turns off usage reporting (Docker env name `NEO4J_dbms_usage__report_enabled`: periods become single underscores, underscores doubled); memory by `NEO4J_server_memory_heap_max__size` and `NEO4J_server_memory_pagecache_size`.
- Image: `neo4j:5.26-community` exists on Docker Hub (checked with `docker manifest inspect`; `5-community` and `2026.04-community` also exist). Pinned tag: `5.26-community`.

## Gate result
Pass: estimate 19.9 h (under 24), no unreadable reply, no runaway with the cap, 5 of 5 questions link, swap stable when other containers are stopped. The retry on a failing reply was not testable.


## Implementation evidence (R1 to R5, 2026-12-24)

### Gates (command map), after R5
- `uv --directory api run ruff check .`: All checks passed. `ruff format --check .`: 440 files already formatted. `mypy`: no issues in 436 source files.
- `uv --directory api run pytest -m "not db and not redis"`: 2020 passed.
- Graph tests against real Postgres and a disposable Neo4j (`neo4j:5.26-community`, testcontainers): `test_db_graph_db.py`, `test_db_graph_builder.py` (16), `test_db_graph_search.py` (11), `test_db_eval_graph.py` (2): all passed. `tests/e2e/test_set_ports_script.py`: 22 passed.
- Not run in this PR: `test_health_probes.py::test_redis_that_answers_is_up` errors with a refused connection to `localhost:6379` (no Redis on that port on this machine); nothing in the change touches Redis. Not compared with `main`.

### AC1 (setting off changes nothing)
`api` image rebuilt with the driver (`docker compose build api`). Against the dev database (6,489 live chunks), top-5 chunk ids of the 5 RAG-3.6 questions with `RETRIEVAL_GRAPH=false`, compared with `baseline_ids.json` from `main`:
```
vector graph off -> IDENTICAL to main | graph_rag: None
hybrid graph off -> IDENTICAL to main | graph_rag: None
hybrid + self-query, graph off -> IDENTICAL to main | graph_rag: None
```
The app builds no driver and no extractor while the setting is off (`test_main_graph_rag.py`); `/health` probes Neo4j only when it is on (`test_graph_db.py`).

### AC2 (compose)
`docker compose config --services` without a profile: `redis db worker migrate api client kafka ingest`. With `--profile graph`: the same and `neo4j`. Started with `docker compose --profile graph up -d neo4j`: healthy in about 45 s, 808 MiB resident (`docker stats`), `dbms.usage_report.enabled=false`, heap max 512 MiB, page cache 256 MiB (read back with `dbms.listConfig`).

### AC3, AC4 (build, resume), real command on the dev database
`python -m app.cli --build-graph` was run for 8 minutes and killed (SIGTERM, a crash as far as the build can tell): 40 lines in the entity cache and 40 `Chunk` nodes (`{'chunks': 40, 'entities': 183, 'mentions': 279, 'relations': 178}`). Run again for 75 s and killed: 45 cache lines, 45 unique keys, 45 `Chunk` nodes (`{'chunks': 45, 'entities': 197, 'mentions': 316, 'relations': 203}`): the first 40 were not asked again. The full build was then started with `--skip-failed` (see "Full build").
A rerun of a finished build leaving the counts equal, and with no model call, is tested on real Neo4j (`test_a_second_run_asks_nothing_and_leaves_the_graph_equal`) and is checked on the full graph below.

### AC5 to AC9, AC12 (tests, not the running app)
Unreadable reply twice, empty reply, model down, cache-only miss naming `--build-graph`, `--skip-failed` and `--retry-failed`, a write failing partway leaving no node, dead chunks and a soft-deleted document removed with their entities, a deleted relation source not steering the search, the same chunks whatever the ids, a chunk only the graph reaches carrying its distance, a graph that does not answer being a 503 with no question or entity in the log: all in the integration and unit tests named above. At DEBUG the neo4j driver's own logger writes the Cypher text (seen in `test_db_graph_db.py` before the fix); `create_graph_driver` pins it to WARNING.

### AC10, AC11
`test_config_graph.py` (refused with the three plannings; a non-local `NEO4J_URI` refused whatever `RETRIEVAL_GRAPH` says; URI and password required when on) and `test_run_settings.py`, `test_eval_run_settings.py` (graph keys recorded only when on; `scores.json`, `baseline.json`, `test_baseline_frozen.py` and `test_committed_scores.py` pass with their bytes unchanged).

## Full build and checkpoint (2026-12-25)
The first full build was stopped at 150 chunks when the self-review found that LangChain accepted replies cut off at the token cap. The cache was set aside (`entities.pre-review.jsonl.bak`, not deleted), the dev graph emptied and the build started again with the fixed extractor.
`python -m app.cli --build-graph --skip-failed` on the dev database, exit 0, started the evening of 2026-12-24 and ended 2026-12-25 09:05 UTC:
```
graph: 6489 chunks written, 6483 extracted by the model, 0 failed and left out, 0 dead chunks removed
{'chunks': 6489, 'entities': 11343, 'mentions': 44207, 'relations': 29530}
```
6483 cache lines for 6489 chunks (six chunks repeat another chunk's text and share its cache key); no `failed` marker (five cache lines contain the word as an entity name). Neo4j resident memory: 1.044 GiB (stop line 1.5 GiB; it was 808 MiB with the 100-chunk graph).

**Idempotence (AC3).** The same command again: `graph: 0 chunks written, 0 extracted by the model, 0 failed and left out, 0 dead chunks removed`; cache lines 6483 before and after; the Neo4j counts above unchanged.

**Most-mentioned entities:** nestjs 536, appmodule 499, user 261, module 231, nestfactory 199, drizzle 196, order 176, ordersservice 169, controller 159, configservice 159. Of 11,343 entities, 332 have more than 20 mentions, 72 more than 60, 21 more than 100.

**Cap checkpoint, the 5 RAG-3.6 sample questions only (never the golden dataset, P2).** Question entities as extracted by the local model; per cap: how many of the 5 questions reach a chunk, and per question (direct chunks, all chunks, most entities reaching one chunk, chunks tied at that top count):

| Cap | Linked | (direct, all, best, tied at top) per question |
|-----|--------|-----------------------------------------------|
| 20 | 5/5 | (18,99,1,99) (13,19,1,19) (24,101,1,101) (6,8,1,8) (48,236,3,1) |
| 40 | 5/5 | (48,379,2,9) (55,285,2,45) (92,586,4,4) (97,662,3,7) (74,669,3,2) |
| **60** | 5/5 | (156,1490,5,45) (191,1286,5,2) (92,848,4,4) (139,928,3,25) (189,1797,5,20) |
| 100 | 5/5 | (272,2821,7,45) (252,2471,6,7) (154,1731,5,4) (194,2082,5,5) (189,2558,5,42) |
| 200 | 5/5 | (387,3825,8,50) (252,2898,7,2) (154,2047,5,13) (194,2580,6,1) (189,2924,6,6) |

Link rate 5/5 at every cap (the stop line was under 3). **Memory is under its line. One plan gate is exceeded and is reported, not hidden:** the plan says to stop when more chunks are tied at the top than the pool (20); at cap 60 two questions have 45 and 25. Those ties are not arbitrary: equal counts are ordered by cosine distance to the question, then file and chunk index (never the random chunk id, ADR-149), so the cut keeps the closest. The cap stays at 60, the value written before the graph existed: a different cap picked on five questions would be tuning, and RAG-6.11.a measures it. Cap 40 has one such question, cap 200 one; no cap has none.

## End to end through the real app, `RETRIEVAL_GRAPH=true`, hybrid mode
In-process `httpx` client on `create_app()` with its lifespan, against the dev Postgres, the full graph and Ollama; the access token minted with the app's own `issue_token` for an existing account (the route and its dependencies are the real ones). Kafka is stopped on this machine, so `/health` is 503 for Kafka in every run below.
```
SEARCH covered  "What is a guard and how does it decide whether a request is handled?": HTTP 200 in 2.0 s
   0.362 recipes/passport.md  0.423 security/authorization.md  0.407 guards.md  0.424 migrating/fastapi.md  0.297 guards.md
SEARCH off-topic "What is the best recipe for chocolate cake?": HTTP 200 in 0.6 s
   0.623 graphql/resolvers-map.md ... (all beyond RETRIEVAL_MAX_DISTANCE 0.55 except two the chat then refuses)
CHAT covered: HTTP 200, events token, sources, done in 16.5 s; answer "A guard is a class annotated with the `@Injectable()` decorator that implements the `CanActivate` interface ..."; sources include guards.md
CHAT off-topic: HTTP 200 in 0.7 s; answer "not found in the docs"; sources: []
```
**Neo4j stopped** (`docker stop`, started again after): `POST /api/v1/search` gave `HTTP 503 {"error": {"code": "SERVICE_UNAVAILABLE", ..., "details": []}}` in 4.5 s (31 s before the retry window was cut to 1 s), the log said `neo4j call failed: ServiceUnavailable` and nothing else from the driver, and `/health` listed `{"check": "neo4j", "status": "down"}` (with Neo4j up it listed only Kafka).

## Still open
- [x] The wiring of the eval, once (2026-12-25): `NEO4J_URI=bolt://localhost:7687 NEO4J_PASSWORD=<throwaway> RETRIEVAL_GRAPH=true uv --directory api run --group eval pytest tests/eval/test_eval_search.py -q -s`: `1 passed in 598.75s`. A disposable Neo4j started (`graph: a disposable Neo4j for this run`), was built from the cache only (`graph: built, 6489 chunks, 0 left out as failed`, 20 s), and the report header read `retrieval vector · no reranker · graph (prompt 1)`. `scores.json` was not changed. Its scores (recall@5 0.7750, MRR@5 0.6583, on a `vector` first stage, one run) are **not a result and not compared**: 6.11.a measures the technique on top of hybrid. The settings validator needs a `NEO4J_URI` and `NEO4J_PASSWORD` in the environment even though the run replaces them with the container's; the first attempt without them failed at once with `retrieval_graph needs neo4j_uri and neo4j_password`.
- [x] The retrieval of the technique was measured in RAG-6.11.a (dropped, `docs/features/RAG-6.11.a/verification.md`); its answer quality is not measured.
