# RAG sandbox

A test project for learning and practising RAG (Retrieval-Augmented Generation): a local RAG over the [NestJS docs](https://docs.nestjs.com). It measures a simple baseline first, then improves search one technique at a time.

## Status
A FastAPI backend with password sign-in, roles and file storage, a Next.js client with a sign-in page, ingestion of the docs into pgvector, and a streaming chat API over them. A search endpoint, the chat page and evaluation are **not built yet**.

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
Needs Docker, and Ollama on the host with `qwen3:8b` and `bge-m3` pulled. Run from the repo root.
```bash
cp api/.env.development.example api/.env.development   # then set the two JWT secrets, 32+ characters, different
docker compose up -d --build
curl localhost:3001/api/v1/health                      # checks Postgres, Redis, Kafka and Ollama
```
The docs to search are fetched, not committed: `./fetch-corpus.sh` puts the 193 Markdown files of the NestJS docs (commit `520d3b0`, see [ADR-114](docs/decisions/ADR-114-nestjs-docs-corpus-source.md)) into `api/assets/corpus/`.

The client is on http://localhost:3000. Sample logins, other ports and a second checkout are covered in the [runbook](docs/RUNBOOK.md).

## Auth
Sign in with `POST /api/v1/auth/sign-in` (email and password). There is no sign-up: development environments seed `admin+d1@example.com` and `client+d1@example.com` to `client+d3@example.com`.

All seeded users share one password, `DEV_SEED_PASSWORD` (defined in [`init_admin.py`](api/app/seeds/items/init_admin.py)):
```
rag-sandbox-dev-password
```
It is public and for development only.

## Where to read next
- [Business model](docs/BUSINESS_MODEL.md): ranked goals, non-negotiables, what is out of scope.
- [Architecture](docs/ARCHITECTURE.md): what exists, what is planned, known landmines.
- [Runbook](docs/RUNBOOK.md) and [glossary](docs/DOMAIN_GLOSSARY.md).
- [Decisions](docs/decisions/): the ADRs.
- [Scope breakdown](https://claude.ai/artifact/C1KD66JAK5974gWzvTtdcm): phases and tasks (private doc).

## Contributing
Work goes on a branch named `feat|fix|chore/RAG-<task id>-<slug>` and into a draft pull request. The commands and rules are in [CLAUDE.md](CLAUDE.md).
