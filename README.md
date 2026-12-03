# RAG sandbox

A test project for learning and practising RAG (Retrieval-Augmented Generation): a local RAG over the [NestJS docs](https://docs.nestjs.com). It measures a simple baseline first, then improves search one technique at a time.

## Status
The repo holds the starter code: a FastAPI backend with sign-in, roles and file storage, and a Next.js client that is still a scaffold. Ingestion, search, chat and evaluation are **not built yet**.

## Planned stack
| Layer | Choice |
|-------|--------|
| Backend | Python, FastAPI, LangChain |
| Frontend | Next.js |
| Database | Postgres with pgvector; Neo4j for GraphRAG only |
| Models (Ollama) | `qwen3:8b` (LLM), `bge-m3` (embeddings, 1024 dimensions) |
| Workers | Kafka for ingestion events, Redis as the queue |
| Evaluation | Ragas and Langfuse |

Everything runs locally, on a 16 GB machine.

## Layout
| Path | What it is |
|------|------------|
| [`api/`](api/README.md) | the backend: REST API and background worker |
| [`client/`](client/README.md) | the web client |
| [`docs/`](docs/) | product goals, architecture, glossary, runbook, decisions |

## Quick start
Needs uv, Node 24 with pnpm 12.4.2, and Docker. Run from the repo root.
```bash
cp api/.env.development.example api/.env.development   # then set the two JWT secrets, 32+ characters, different
docker compose --project-directory api up -d --build
curl localhost:3001/api/v1/health                      # {"status":"ok"}

pnpm --dir client install --frozen-lockfile
pnpm --dir client dev                                  # http://localhost:3000
```
Problems such as a taken port are covered in the [runbook](docs/RUNBOOK.md).

## Where to read next
- [Business model](docs/BUSINESS_MODEL.md): ranked goals, non-negotiables, what is out of scope.
- [Architecture](docs/ARCHITECTURE.md): what exists, what is planned, known landmines.
- [Runbook](docs/RUNBOOK.md) and [glossary](docs/DOMAIN_GLOSSARY.md).
- [Decisions](docs/decisions/): the ADRs.
- [Scope breakdown](https://claude.ai/artifact/C1KD66JAK5974gWzvTtdcm): phases and tasks (private doc).

## Contributing
Work goes on a branch named `feat|fix|chore/RAG-<task id>-<slug>` and into a draft pull request. The commands and rules are in [CLAUDE.md](CLAUDE.md).
