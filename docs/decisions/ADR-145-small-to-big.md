# ADR-145 — Small-to-big: match child chunks kept in their own table, return today's chunk

- **Date:** 2026-12-19
- **Status:** accepted
- **Deciders:** maintainer (signed plan of RAG-6.8; small children over expansion at search time, parent of today's size)
- **Ticket:** RAG-6.8

## Context
A chunk is up to 1000 characters and one embedding stands for all of it, so a question that matches one sentence of it can be outweighed by the
rest. Small-to-big embeds small pieces for matching and hands the model the bigger text they came from.

## Decision
- **Children of about 300 characters** (`CHILD_CHUNK_SIZE`, overlap 50) are cut from each live chunk, the parent, by
  `python -m app.cli --build-child-chunks`. Only the child's text is embedded (ADR-120). The ingest consumer is unchanged.
- **They live in `chunk_children`, not in `chunks`.** Rows in `chunks` would need a parent/child filter in every query, with run 0 depending on none
  being missed, and would add rows to the baseline's table and indexes. `chunks.parent_id` (2.2) stays empty.
- **Only the vector leg changes** (`ChildVectorSearch`), alone in `vector` mode and inside the fusion in `hybrid`. The keyword leg ranks parents.
- **The search is exact**: every live child's distance, grouped by parent, best child first. No vector index, no `ef_search`, always the asked number
  of parents. The baseline search is exact too (ADR-143).
- **A returned parent carries its own distance to the question**, so the "not found" limit (0.55, ADR-123) means what it meant.
- **A live chunk without a child is a 503** that names the command, not a silently smaller search.
- **Off by default** (`RETRIEVAL_SMALL_TO_BIG`), recorded in `scores.json` as `small_to_big`, `child_chunk_size`, `child_chunk_overlap` only when on.

## The revisit trigger of ADR-121
ADR-121 named "chunk trees arrive (6.8)". A child counts only while its parent and document are live: every query joins them, so replacing a file
changes nothing in `DocumentStore`. The children of soft-deleted parents stay in the table. The new chunks of a replaced file have no children
until the command is run again.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| Widen a found chunk with its neighbours at search time | the ranking does not change, so a retrieval-only eval can show little |
| Parents larger than today's chunk | the prompt grows, a second change in one run (P2) |
| Children as rows of `chunks` with `parent_id` | see above |
| Children built during ingestion | changes the consumer and its run time for a technique that is off |
| Falling back to the chunk's own embedding when it has no child | two rankings mixed, and a run would not measure what its settings say |

## Consequences
- 22,970 child vectors, 131 MB of table; the build took 11 min 42 s. No new model or service (P4).
- A search reads every child vector: 85 to 130 ms on a test table of that size, plus about 4 ms for the coverage check.
- Parents are ordered by their best child but judged by their own distance, so the nearest chunk can be missing from the list and the chat can
  refuse more often.
- The corpus reset has to truncate `chunk_children` too (`docs/RUNBOOK.md`).

## Revisit when
RAG-6.8.a has its numbers, or chunking changes (6.9), which makes the children stale.

Measured (RAG-6.8.a, 2026-12-20): dropped. Against hybrid, 3 runs each, recall@5 0.7833 vs 0.8583 and MRR@5 0.6379 vs 0.6332. It stays off
(`docs/features/RAG-6.8.a/verification.md`).
