# ADR-108 — Run Ollama on the host, outside the compose stack

- **Date:** 2026-12-04
- **Status:** accepted
- **Deciders:** maintainer
- **Ticket:** RAG-1.3

## Context
Task 1.3 lists Ollama among the compose services. The machine is a Mac: a container gets no GPU there, the Docker VM is limited to 7.75 GiB, and `qwen3:8b` alone takes about 5 GB. Ollama already runs natively with both models.

## Decision
Ollama runs on the host. Containers reach it at `http://host.docker.internal:11434`, programs on the host at `http://localhost:11434`. The URLs are `OLLAMA_LLM` and `OLLAMA_EMB`.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| An `ollama` service in compose | CPU only, a second copy of the models, and the Docker VM would need much more memory |
| Host by default plus an optional compose profile | two setups to keep working |

## Consequences
- Positive: the models use the GPU; the Docker VM stays small.
- Accepted cost: `docker compose up` does not start or check Ollama. It is a prerequisite (docs/RUNBOOK.md).
- Accepted cost: written for Docker Desktop on macOS, which reaches an Ollama listening on `127.0.0.1`. Linux would need another route.
- Follow-ups: task 1.5 reads the variables and checks Ollama in `/health`.

## Revisit when
The project has to run on a machine without a host Ollama.
