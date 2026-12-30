# ADR-105 — Run the whole RAG stack locally

- **Date:** 2026-12-03 (recorded from the project docs)
- **Status:** accepted; the row "Cloud model or tracing APIs" is narrowed by ADR-156 (RAG-8.2): a cloud provider only when a setting chooses it on purpose
- **Deciders:** maintainer
- **Ticket:** none

## Context
The project is for learning RAG on one 16 GB machine.

## Decision
LangChain in the FastAPI backend; Postgres with pgvector (Neo4j for GraphRAG only); Ollama with `qwen3:8b` and `bge-m3` (1024 dimensions); Ragas and Langfuse run locally.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| Cloud model or tracing APIs | the project is a local RAG |

## Consequences
- Accepted cost: memory limits model size and how much runs at once.
- Follow-ups: index type (HNSW or IVFFlat) and chunking are open questions.

## Revisit when
The stack no longer fits in memory.
