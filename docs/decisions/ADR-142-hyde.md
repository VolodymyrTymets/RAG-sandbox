# ADR-142 — HyDE: a hypothetical passage is searched with the question and the rankings are fused

- **Date:** 2026-12-19
- **Status:** accepted
- **Deciders:** maintainer (signed plan of RAG-6.5; fuse rather than replace)
- **Ticket:** RAG-6.5

## Context
A question and the passage that answers it use different words and a different form. Run 0 misses 8 of 40 golden questions, 7 of them how-to. HyDE searches an answer-shaped text that the model writes. ADR-138 named it as fitting the query-planning point.

## Decision
- **Fuse, not replace.** The passage is embedded and ranked with the current `RETRIEVAL_MODE` over the same pool as the question, and the two rankings are fused by RRF. The HyDE paper searches the passage alone; keeping the question's ranking guards against a bad passage and reuses the audited merge.
- **The distance stays the question's,** so the chat's "not found in the docs" limit reads what it always read (P3). Reranking scores against the question only.
- **The passage** comes from `qwen3:8b` at temperature 0 as plain text, cut to 1000 characters (a constant, not `CHUNK_SIZE`). It is never shown, stored or put in the prompt, and neither it nor the question is logged.
- **No fallback:** a model that cannot write it is a 503 (P2, ADR-135).
- **Off by default** (`RETRIEVAL_HYDE`), recorded in `scores.json` as `hyde` only when on. **Refused together with multi-query** at startup: both plan extra queries, and a run measures one change.
- **Structure:** `retrievals/hyde/` (`passage.py`, `planning.py`); the merge both planning techniques use is `FusedPlanning` in `retrievals/fused_planning.py`; `PlanningFactory` in `retrievals/planning.py` picks the planning, as `SearchFactory` does for the first stage, so `RetrievalService` gains no branch per technique and ADR-138 stands. The base has its own module because the factory imports `MultiQueryPlanning`, which imports the base. The factory raises when given both techniques.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| Replace the question's search with the passage's | one bad passage would decide the whole result |
| Run HyDE with multi-query | two changes in one run (P2); multi-query was measured and dropped |
| Fall back to the question alone when the model fails | a measured run would silently measure something else |
| A setting for the passage length | nothing is measured yet |

## Consequences
- One more chat-model call per search: 5 to 6 s measured, against 0.1 s without. No second model in memory (P4).
- A passage can invent an API (seen for rate limiting). It only steers the search.
- Not yet measured: RAG-6.5.a decides whether it stays (`docs/EVALUATION.md`).

## Revisit when
6.5.a has its numbers, or a third planning technique needs a different merge.
