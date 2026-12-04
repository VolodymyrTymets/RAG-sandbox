# RAG-1.3 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr - 2026-12-04

Signing also approves: (a) rewriting frozen `0001_init` and deleting revisions `0002` and `0003`; (b) deleting or
rewriting the tests and assertions that describe the old three-revision history and PostGIS (B3), listed in R1;
(c) edits to `docker-compose.yml` and the migrations ("ask first" paths).

Pattern followed: the `db` and `redis` services in `docker-compose.yml` with `set-ports.sh` (ADR-106): healthcheck,
`EXPOSE_*` host port on `127.0.0.1`, named volume, `my_network`. Branch: `feat/RAG-1.3-compose-pgvector-kafka`.

## Contract changes
- data, **breaking**: revisions `0001` to `0003` become one `0001_init` that builds the current models. A database at
  `0003_drop_unused` cannot upgrade. The compose database moves to a new volume `pgvectordata`, so the old `pgdata`
  volume is neither read nor deleted: sample data is seeded again.
- config: new `OLLAMA_LLM`, `OLLAMA_EMB`, `VECTOR_DIMENSION` in the env templates (nothing reads them until 1.5).
- developer commands: `set-ports.sh <BASE>` also sets Kafka to BASE+4 (`EXPOSE_KAFKA_PORT`, default 9092).
- REST and `openapi.json`: unchanged.

## Requirements (ordered, one commit each)

**Throwaway stacks:** checks run as `docker compose -p rag13-<requirement> ...`, so the default project is untouched
until the final run. The running `rag-sandbox` stack is stopped first with `docker compose down` (no `-v`), after the
maintainer confirms, because the ports collide. A migration downgrade to base and any volume removal run only after
the maintainer confirms in that message (C4), and only against `rag13-*` projects.

**Step 0, done 2026-12-04:** from the running `api` container, `host.docker.internal:11434/api/tags` listed
`bge-m3:latest` and `qwen3:8b`.

**Test removals (B3):** the PR body lists each deleted test next to the one that now covers it, or says its subject is
gone. A narrowed assertion carries a `WHY: <reason, RAG-1.3>` line.

### R1 — pgvector replaces PostGIS, one initial revision (M)
- files: `migrations/versions/0001_init.py` (rewrite: `CREATE EXTENSION IF NOT EXISTS vector`, the two enums, the six
  current tables and their indexes, `SeedHistory` included; frozen, imports nothing from `app`; rollback note);
  delete `0002_seed_history.py`, `0003_drop_unused.py`; `migrations/env.py` (drop the `spatial_ref_sys` filter);
  `app/models/system.py` (docstring); `docker-compose.yml` (`db`: `pgvector/pgvector` pg16 image with a pinned version
  tag, volume `pgvectordata`); `tests/utils/db.py`, `tests/conftest.py` (same image, names)
- tests: `tests/unit/test_initial_revision.py` (one head, tables, keys, indexes, foreign keys and enums match the
  models; `vector` installed first; downgrade keeps it; Node column-order and dropped-column tests removed);
  delete `tests/unit/test_seed_history_revision.py` (its table is covered by the former);
  `test_db_migrations.py` (upgrade, check, downgrade, upgrade; `vector` present, `postgis` absent; the two
  step-downgrade tests removed); `test_test_database.py`; `e2e/test_docker_image.py` (plain Postgres now fails on
  `extension "vector" is not available`)
- written first: the `vector`-extension assertion, seen failing on the old history
- executed how: `-p rag13-r1` up for `db` and `api`; `psql` lists extensions and tables; `alembic check`,
  `downgrade base`, `upgrade head` in the API container; seeded sign-in with `curl`; full pytest and e2e
- risk: the new initial revision differs from the old head. Proof: `pg_dump --schema-only --schema=public
  --exclude-table=spatial_ref_sys` of the old head before the rewrite and of the new one after it, so PostGIS's own
  objects are left out; the only differences expected are column order

### R2 — Kafka broker (M)
- files: `docker-compose.yml` (`kafka`: pinned `apache/kafka` 4.x, one KRaft node, listeners `kafka:19092` for
  containers and `localhost:${EXPOSE_KAFKA_PORT:-9092}` for the host, replication factors 1, heap limited to 512 MB,
  volume `kafkadata`, healthcheck with `kafka-broker-api-versions.sh` and a small heap); `set-ports.sh` (BASE+4)
- test: `tests/e2e/test_set_ports_script.py` (Kafka port, written first)
- executed how: check the image's environment settings with Context7 and the tag with `docker manifest inspect`;
  `-p rag13-r2` up; `docker compose ps` healthy; create a topic, produce and consume one message; connect to the
  published port from the host; restart the broker and read the message again; `./set-ports.sh` is run by the
  maintainer (the agent never writes env files)
- no service depends on `kafka` yet (nothing connects before 1.5)
- risk: memory; volume permissions of the non-root image user

### R3 — Ollama on the host and its settings (S)
- files: `api/.env.example` (`http://localhost:11434`, ports comment gains Kafka), `api/.env.development.example`
  (`http://host.docker.internal:11434`); both get `VECTOR_DIMENSION=1024`. These replace the uncommitted lines the
  maintainer added to the two templates
- maintainer: in `api/.env` and `api/.env.development` rename `VECTOR_DEMENTION` to `VECTOR_DIMENSION`, and in
  `api/.env.development` point both `OLLAMA_*` at `host.docker.internal`
- test: none (no code reads them); executed how: from the `api` container, request `/api/tags` on
  `host.docker.internal:11434` and see both models; then the whole stack: `docker compose up -d --build`,
  `docker compose ps`, `curl` health, `docker stats --no-stream`, and `ollama ps` with a model loaded
- risk: Ollama listens on `127.0.0.1` only; Docker Desktop is expected to forward to it. If it does not, stop and
  report rather than open Ollama to the network

## Docs to update in this PR
- [ ] spec.md checked off
- [ ] ADR-108 (Ollama on the host, a departure from the task text; Linux would need another route)
- [ ] ADR-109 (pgvector replaces PostGIS, history squashed once, later changes are new revisions again; Kafka as one
      KRaft node; measured memory)
- [ ] docs/ARCHITECTURE.md (stack, ports, planned list, remove the two PostGIS landmines)
- [ ] docs/RUNBOOK.md (ports, Ollama prerequisite and check, database reset, old volumes, Kafka exposure warning)
- [ ] README.md, api/README.md (PostGIS and "not built yet" wording); CLAUDE.md dev-server row (adds kafka)
- [ ] `.claude/rules/protected-paths.md`: remove the deleted `0002_seed_history.py` line (ask-first path)
- [ ] docs/DOMAIN_GLOSSARY.md: no new domain term

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| squash changes the schema | later phases build on a wrong base | schema dump diff in R1 |
| stack plus models exceed 16 GB | P4 broken | `docker stats` and `ollama ps` in R3 |
| host Ollama unreachable from containers | AC5 fails | step 0: passed |

## Assumptions
- `OLLAMA_LLM` and `OLLAMA_EMB` are base URLs, as written in the task, not model names.
- "Health checks pass" means compose healthchecks for `db`, `redis`, `kafka`; Ollama is checked by request, not by compose.
- Kafka and its host port have no authentication: local only, published on `127.0.0.1` (same note as Redis).
- No new runtime dependency. `.serena/` and the uncommitted
  `.claude/settings.json` change (it moves push, `gh` and Docker commands from ask to allow) stay out of this PR.
- If the measured memory does not fit 16 GB, stop and report (B4).
