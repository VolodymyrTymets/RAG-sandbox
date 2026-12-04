# RAG-1.5 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr - 2026-12-04

Signing also approves: (a) new runtime dependencies `langchain-ollama`, `aiokafka` and `ollama` (C2); (b) moving the
liveness assertions of existing tests from `/health` to `/health/live` (B3, the files named in R3 and R4); (c) the new error code
`SERVICE_UNAVAILABLE` (ADR-110).

Pattern followed: `app/core/queue.py` (client built from `Settings`, connects only on use, a protocol seam tests fake,
outages are logged and never swallowed) and the `get_x_service` providers in `app/dependencies.py` with a router per
feature (`api-conventions.md` 1).
Branch: `feat/RAG-1.5-config-langchain-health`.

## Contract changes
- REST, **breaking**: `GET /api/v1/health` returns `{"status":"ok","checks":{"postgres","redis","kafka","ollama"}}`
  or 503 `{"error":{"code":"SERVICE_UNAVAILABLE","message","details":[{"check","status":"down"}]}}`. New
  `GET /api/v1/health/live` returns the old `{"status":"ok"}`. No client code calls either today.
- config: new `OLLAMA_LLM_MODEL`, `OLLAMA_EMB_MODEL`, `KAFKA_BOOTSTRAP_SERVERS`; `OLLAMA_LLM`, `OLLAMA_EMB`,
  `VECTOR_DIMENSION` start being read. All have defaults.
- generated output: `api/openapi.json` via `uv --directory api run python -m app.cli --export-openapi`.
- data: none.

## Requirements (ordered, one commit each)

### R1 — Settings, env templates, ports (S)
- files: `app/config.py` (six fields; both Ollama URLs must be http(s); `vector_dimension > 0`),
  `.env.example` and `.env.development.example` (new variables; `kafka:19092` in the container template),
  `set-ports.sh` (writes `KAFKA_BOOTSTRAP_SERVERS` to `api/.env`)
- layer: config
- test: `tests/unit/test_config.py` (defaults, overrides, bad URL and size refused);
  `tests/e2e/test_set_ports_script.py` (written first)
- executed how: `uv --directory api run poc-base-fast-api` on the host (reads `api/.env`, which lacks the new
  variables), then `curl` health; `set-ports.sh` itself is run by the test only,
  in a temporary copy
- maintainer step: add `KAFKA_BOOTSTRAP_SERVERS=kafka:19092` to `api/.env.development` (the agent never writes env files)

### R2 — LangChain clients and the cloud-tracing guard (M)
- files: `pyproject.toml`, `uv.lock` (via `uv add`: `langchain-ollama`, `ollama`); `app/core/llm.py` (new:
  `create_chat_model(settings)`, `create_embeddings(settings)`, `forbid_cloud_tracing(environ)`); `app/main.py`
  (`create_app` calls the guard)
- layer: core. No provider in `dependencies.py` until a route needs one (4.2)
- test: `tests/unit/test_llm.py` (clients carry URL and model from settings, nothing connects; each tracing variable
  refused, `false` and unset accepted)
- executed how: before the commit, read the installed `langsmith` and `langchain-ollama` source for the exact variable
  and parameter names (D4); then `docker compose up -d --build api` and, in the container, one completion and one
  embedding through these functions (AC2); `LANGSMITH_TRACING=true` boot refused
- risk: `langsmith` arrives as a dependency of `langchain-core`; it must stay off (P1)

### R3 — Health router and `/health/live` (S)
- files: `app/routers/health.py` (new: `/health` still static, `/health/live`), `app/main.py` (remove the inline
  route; add to `ROUTERS` and `TAGS`), `openapi.json` (regenerated)
- layer: router
- test: `tests/integration/http/test_health.py` (new route). Tests that use `/health` only to ask "is the process
  up" move to `/health/live`, each with `WHY: <reason, RAG-1.5>`: `test_health.py`, `test_http_client.py`,
  `test_http_request_id.py`, `test_db_session.py`, `e2e/test_shutdown.py`, `e2e/test_docker_image.py`,
  `e2e/test_db_seed_entrypoints.py`, `e2e/test_worker_arq.py`
- executed how: `curl -i` both routes on the running stack
- risk: none

### R4 — Dependency checks in `/health` (M)
- files: `pyproject.toml`, `uv.lock` (`aiokafka`); `app/core/health.py` (new: a `Probe` protocol and the four probes:
  `SELECT 1`, Redis `PING`, Kafka cluster metadata, Ollama model list); `app/services/health.py` (new: runs probes
  concurrently, 2 s each, logs check name and exception type only); `app/schemas/health.py`;
  `app/core/errors.py` (`SERVICE_UNAVAILABLE`, 503); `app/dependencies.py` (`get_health_service`);
  `app/routers/health.py` (documents 200 and 503); `openapi.json`
- layer: core, service, schema, router. No session commit: the Postgres probe reads through the engine
- test: `tests/unit/test_health_service.py` (all up; one down; all down; a hanging probe is cut off; no exception
  text in result or log); `tests/unit/test_errors.py` (new case); `tests/integration/db/test_health_probes.py`
  (Postgres and Redis up on the test containers; each probe down against a closed port; Ollama up, missing model and
  down against a local fake HTTP server); `tests/integration/http/test_health.py` (200 and 503 body through
  `dependency_overrides`). `test_health_service.py` also covers two spec edge cases: no engine means `postgres`
  down, and two different Ollama URLs are both checked under one result. The CORS tests in `test_health.py` and the
  200 and preflight tests in `test_http_security_headers.py` move to `/health/live` with a `WHY:`; the 405 test in
  `test_http_errors.py`, the docs and the OpenAPI tests stay as they are
- executed how: stack up, `curl -i /api/v1/health` is 200; then `docker compose stop kafka`, `redis`, `db` one at a
  time (503 naming it, then start again); `docker compose pause kafka`, then
  `curl -s -o /dev/null -w '%{http_code} %{time_total}\n' localhost:3001/api/v1/health` (503 in about 2 s), then
  `unpause`; Ollama stays running, and `docker compose run --rm -d -p 127.0.0.1:3011:3001 -e <override> api` is
  curled with `OLLAMA_EMB=http://localhost:1` and with `OLLAMA_EMB_MODEL=not-pulled`;
  `docker stats --no-stream` before and after (AC8)
- risk: Kafka client may retry past the timeout or log the broker address; Redis `PING` needs the password path

## Docs to update in this PR
- [ ] spec.md checked off
- [ ] docs/decisions/ADR-110 (health contract, `SERVICE_UNAVAILABLE`, liveness route, `langchain-ollama` and
      `aiokafka`, tracing guard, a probe-based service on the engine rather than a session, measured memory)
- [ ] docs/ARCHITECTURE.md (Ollama and Kafka are now called; remove the static-health landmine)
- [ ] docs/RUNBOOK.md (health output, new variables, failures); README.md and api/README.md (curl, wording)
- [ ] docs/DOMAIN_GLOSSARY.md: no new domain term

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| LangChain sends traces to a cloud | breaks P1 | R2 reads the installed source; guard and its test |
| a new library fails on Python 3.14 | R2 or R4 blocked | `uv pip compile` resolved wheels on 2026-12-04; import in R2 |
| a probe hangs the request | `/health` unusable | hanging-probe test; `docker compose pause kafka` |
| env file lacks the Kafka address | `/health` 503 in the stack | maintainer step in R1, checked in R4 |

## Assumptions
- `OLLAMA_LLM` and `OLLAMA_EMB` stay base URLs (RAG-1.3); model names are separate variables.
- `/health` stays unauthenticated: ports are published on `127.0.0.1` and the body names only the failed check.
- `api` gets no `depends_on: kafka`: the API starts without Kafka and `/health` reports it.
- The vector size is proven by running one embedding (AC2), not by `/health`, which must not load a model.
- No automated test runs a real Kafka or a real model; both are proven by execution and listed in the PR as such.
- `.serena/` stays out of this PR.
