# ADR-146 — Contextual retrieval: a written context per chunk, indexed beside the chunks

- **Date:** 2026-12-20
- **Status:** accepted
- **Deciders:** maintainer (signed plan of RAG-6.9: written by the local model, its own table, both rankings)
- **Ticket:** RAG-6.9

## Context
A chunk is embedded and word-indexed on its own text, so a chunk that does not name its module or page can be missed by a question that does.
Contextual retrieval puts a short context, written from the whole file, in front of each chunk before indexing it.

## Decision
- **`qwen3:8b` writes the context** (temperature 0, no thinking), one call per chunk, by `python -m app.cli --build-contextual-chunks`.
- **It lives in `chunk_contexts`**, with the text to index, its embedding and its `tsvector`. `chunks` is not changed or re-ingested, so run 0 stays
  reproducible. The scope row's "full re-ingestion" is met by indexing every chunk again.
- **Both rankings read it**: the vector ranking and, in `hybrid` mode, the keyword one. The search is exact (ADR-143).
- **A result is the chunk itself**, with its own text and distance, so the prompt, sources, reranker, MMR, excerpt matching and the "not found"
  limit (0.55, ADR-123) read what they read before. Only the order comes from the context.
- **A file over 40,000 characters is shown in fixed windows** of that size; a chunk belongs to the window it starts in. Fixed windows keep the start
  of the prompt, so Ollama reads each window once. A chunk's place is found ignoring whitespace (the chunker strips indentation), from the first
  chunk of the file on, so a resumed build places it as a whole one does.
- **Ollama is called directly** (`core/context_model.py`, `httpx`), not through `ChatOllama`: an over-long prompt is otherwise cut at its start
  without an error, and only the request field `truncate: false` turns that into a 400 (seen on Ollama 0.40.24). `ChatOllama` has no such field.
- **The model is unloaded when the build moves to another window** (`keep_alive: 0`). The model server keeps earlier prompt states in RAM, up to
  8 GB beside the 7 GB model, and the build swapped (R0: 15.1 GB footprint). The request API has no option to limit that cache.
- **Contexts are cached** in `api/assets/contexts/contexts.jsonl` (git-ignored), keyed by model, prompt version, window size and start, `num_ctx`,
  `num_predict`, file hash and chunk text. The eval builds its own database from the cache only and fails on a miss: it never writes contexts itself.
- **The window, `num_ctx` and the prompt are constants**, not settings, unlike `CHILD_CHUNK_SIZE`: a cached context is only valid for the values it
  was written with. A run records them (`context_prompt`, `context_window`, `context_num_ctx`, `context_num_predict`).
- **A live chunk without a row is a 503** that names the command. **Off by default** (`RETRIEVAL_CONTEXTUAL`), refused with small-to-big.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| Title and heading path as the context, no model | not the technique |
| Replace `chunks.embedding` by re-ingesting | run 0 would need another ingestion to reproduce |
| The whole file in every prompt | the largest file needs about 62,000 tokens, more memory than the machine has (P4) |
| A window centred on each chunk | the prompt start changes on every call, so each call reads the window again |
| Writing contexts during ingestion | hours added to the consumer for a technique that is off |

## Consequences
- A first build takes hours; `docs/features/RAG-6.9/verification.md` has the measured time. It holds about 8 GB of model memory (P4).
- A changed file needs the command run again, or every search is a 503 while the setting is on.
- The cache is per machine: another machine writes the contexts again, worded somewhat differently.
- A long file's later windows do not show its title.
- The corpus reset has to truncate `chunk_contexts` too (`docs/RUNBOOK.md`).

## Revisit when
RAG-6.9.a has its numbers, or chunking changes.

**Measured (RAG-6.9.a, 2026-12-23):** hybrid + contextual against hybrid, 3 runs each, retrieval only: recall@5 0.8167 against 0.8750 (spread 0.0500), MRR@5 0.6858 against 0.6621 (spread 0.0367). Dropped by the rule of the spec: the setting stays, off. See `docs/features/RAG-6.9.a/verification.md`.
