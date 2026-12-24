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

## Pending until the full graph exists (about 21 hours of build)
- [ ] Full build finished: counts, failed chunks, a rerun leaving the counts equal.
- [ ] R3 checkpoint on the full graph: most-mentioned entities and `GRAPH_MAX_ENTITY_CHUNKS`, link rate on the 5 sample questions (stop under 3 of 5), chunks tied at the top per question, Neo4j resident memory (stop over 1.5 GB).
- [ ] AC6 end to end: `POST /api/v1/search` and the chat with `RETRIEVAL_GRAPH=true` against the full graph, one covered and one off-topic question, request and response recorded; `/health` with Neo4j up and down.
- [ ] The wiring of the eval, once: `RETRIEVAL_GRAPH=true uv --directory api run --group eval pytest tests/eval/test_eval_search.py` (scores not logged or compared).
