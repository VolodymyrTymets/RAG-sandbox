# ADR-143 — Self-query: a soft docs-section filter taken from the question

- **Date:** 2026-12-19
- **Status:** accepted
- **Deciders:** maintainer (signed plan of RAG-6.6; soft filter, section from the file path, page names in the prompt, keep RRF)
- **Ticket:** RAG-6.6

## Context
A question often names its area of the docs, and a chunk of another area that reads alike can outrank the right one. Self-query takes a metadata
filter out of the question. The chunks' only metadata is their heading path.

## Decision
- **The section is the top folder of `documents.source_path`** (20 folders; the 16 root files have none). No migration and no re-ingestion, so run 0 stays comparable.
- **The filter is soft.** The question is ranked over everything and again within the section, with the current `RETRIEVAL_MODE`, and the two rankings are fused by RRF (`FusedPlanning`). A hard filter would lose the answer on every wrong pick.
- **What this does not protect:** with pools of 5, two disjoint rankings interleave, so the unfiltered ranks 1 and 2 stay for certain, rank 3 by the id tie-break, and ranks 4 and 5 are pushed out. A larger pool (reranking) changes this: chunks in both lists then rise above the rest. Kept knowingly; 6.6.a measures it.
- **The model sees each section with its page names,** read from the stored live documents on every search. With folder names alone it sent most core questions to `fundamentals` and RabbitMQ to `mcp` (RAG-6.6 R0).
- **The reply is a JSON schema** whose `section` is one of the names or the string `none` (a JSON `null` in the list was never chosen), `qwen3:8b`, temperature 0. Anything else, or no answer, is a 503 with no fallback (P2, ADR-135).
- **The extracted text is the question itself;** no separate query is written.
- **Off by default** (`RETRIEVAL_SELF_QUERY`), recorded in `scores.json` as `self_query` only when on. **Refused together with multi-query or HyDE.**
- **Structure:** `retrievals/self_query/` (`extractor.py`, `sections_extractor.py`, `planning.py`). `QueryVector` became a `NamedTuple` with an optional `section`, and `FirstStageSearch.rank` takes one, because a planner is shared between requests and keeps nothing of one. The planner gets a `SectionsExtractor` injected, which reads the sections of the live documents on its own session (PR 43 review). A query whose vector is `None` reuses the question's embedding, so self-query embeds nothing of its own.
- **No `hnsw.iterative_scan`:** the app's vector statement is an exact search, so a filter cannot thin it.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| Hard filter | a wrong section loses the answer |
| The unfiltered top 4 plus one section slot | the effect would be very small |
| A `section` field written at ingestion | a chunker change and a backfill for what the path already says |
| Folder names only, or hand-written hints | too weak (R0); manual tuning that can drift from the corpus |
| LangChain `SelfQueryRetriever` | hides how the technique works (goal 1) |

## Consequences
- One more chat-model call per search: about 0.6 s warm, against 0.1 s without. No second model in memory (P4).
- A wrong pick is visible in the results (seen for the guard question, whose file is at the root).
- The HNSW index of `chunks` is not used by the vector statement, with or without this ticket; a corpus much larger than 6489 chunks would need that looked at, and then the filtered ranking too.
- Measured in RAG-6.6.a (2026-12-19, search only, 3 runs a side): kept, off by default. MRR@5 +0.0300 over hybrid, recall@5 -0.0083; a narrow result (`docs/features/RAG-6.6.a/verification.md`).

## Revisit when
6.6.a has its numbers, or the corpus gets metadata of its own (admin uploads, 7.1).
