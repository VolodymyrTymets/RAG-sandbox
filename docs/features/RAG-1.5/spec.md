# RAG-1.5 — Backend config and LangChain wiring

## Problem
The backend does not read the Ollama or vector settings, cannot create a model or an embedding client, and
`/api/v1/health` answers `ok` even when Postgres, Redis, Kafka or Ollama is down.

## Goal / business value
Ranked goal 1 (learn and practise RAG): the wiring every later phase calls. Non-negotiables P1 (all local) and
P4 (fits 16 GB). Closes Phase 1: "the backend can reach both models".

## Scope
- in: settings for Ollama, model names, vector size and Kafka; LangChain chat and embedding clients built from those
  settings; a guard against cloud tracing; `/health` checking Postgres, Redis, Kafka and Ollama; a static
  `/health/live`.
- **out (explicit):** chat, retrieval, prompts or any endpoint that calls a model (3.x, 4.2); Kafka topics, producers
  and consumers (3.2); vector columns (2.2); the `langchain` umbrella package; Langfuse (5.5); health checks for the
  worker; a Docker healthcheck for the `api` service.

## Acceptance criteria
- [x] AC1 Given env files without the new variables, when the app boots on the host, then it starts with the defaults
      (`localhost` Ollama and Kafka, `qwen3:8b`, `bge-m3`, 1024).
- [x] AC2 Given the running stack with host Ollama, when the chat client is asked for a completion and the embedding
      client for one vector inside the `api` container, then a completion returns and the vector has
      `VECTOR_DIMENSION` values.
- [x] AC3 Given all four dependencies up, when `GET /api/v1/health`, then 200 with `status: ok` and each check `ok`.
- [x] AC4 Given one or more dependencies down, when `GET /api/v1/health`, then 503 with code `SERVICE_UNAVAILABLE`
      and one detail per failed check, within a bounded time, without addresses, passwords or exception text.
- [x] AC5 Given any state of the dependencies, when `GET /api/v1/health/live`, then 200 `{"status":"ok"}`.
- [x] AC6 Given a LangSmith or LangChain tracing variable set to a true value, when the app boots, then it refuses to
      start and names the variable.
- [x] AC7 `./set-ports.sh <BASE>` points `KAFKA_BOOTSTRAP_SERVERS` in `api/.env` at BASE+4.
- [x] AC8 The memory use of the `api` container is measured before and after and recorded (P4).

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| Ollama answers but a configured model is not pulled | `ollama` check is down | assumed |
| a hanging Postgres | `/health` takes about 4 s, not 2 (ADR-110) | measured |
| `OLLAMA_LLM` and `OLLAMA_EMB` name different servers | both are checked, each for its own model; one `ollama` result | assumed |
| no `DATABASE_URL` | `postgres` check is down; the app still boots | follows today's boot behaviour |
| a dependency hangs | its check is down after the timeout; the others still report | assumed |
| dependency down at boot | the app starts anyway | task text: "FastAPI starts" |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Which new libraries? | `langchain-ollama`, `aiokafka` | answered 2026-12-04 |
| 2 | Behaviour of `/health` when something is down? | 503 in the error shape, plus `/health/live` | answered 2026-12-04 |
| 3 | Names of the new variables? | `OLLAMA_LLM_MODEL`, `OLLAMA_EMB_MODEL`, `KAFKA_BOOTSTRAP_SERVERS` | no, correct if wrong |
| 4 | Check timeout? | 2 seconds per check, run concurrently, not configurable | no |
