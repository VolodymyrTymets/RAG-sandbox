# ADR-138 — RetrievalService split by technique: one module per strategy, in one folder

- **Date:** 2026-12-18
- **Status:** accepted
- **Deciders:** maintainer (comment on the RAG-6.4 plan; signed plan of RAG-6.4.0)
- **Ticket:** RAG-6.4.0

## Context
`retrieval.py` held the vector ranking, the keyword ranking, hybrid fusion, multi-query and reranking in one class of about 350 lines. Each technique (6.1, 6.2, 6.3) added branches to `search`, and the next ones (HyDE, filters, MMR) would have added more. The maintainer asked for each technique in its own strategy, applied only when enabled. The change must not move any result: run 0 and its floor stay valid (P2).

## Decision
- **One folder, `app/services/chat/retrieval/`**, with a docstring-only `__init__.py` (ADR-119: no re-export). Importers use the full module paths: `retrieval.service` (`RetrievalService`), `retrieval.chunks` (`RetrievedChunk`, `headings_of`, `ChunkRow`), `retrieval.ranking` (`TEXT_SEARCH_CONFIG`, `HybridRanking.fuse`). A sub-folder inside a feature folder is new; `.claude/rules/api-project-structure.md` names it. Logger names follow the module paths, as in ADR-119.
- **Three extension points, not one interface** (`strategies.py`), because the stages differ in input and output:
  - first-stage ranking: `VectorRanking` (the baseline of run 0) or `HybridRanking` (ADR-134); a real choice between two algorithms;
  - query planning: `MultiQueryPlanning` (ADR-137) says which queries besides the question are searched and merges their rankings; HyDE (6.5) fits the same point;
  - rescoring: `CrossEncoderRescoring` (ADR-135) reorders the pool and keeps the best `k`.
- **A disabled technique returns an empty state (PR review, 2026-12-18).** Every strategy is always built; the service has no `if technique is None` branch. `MultiQueryPlanning` with no expander plans no query and its merge returns the rows as they are; `CrossEncoderRescoring` with no reranker asks the first stage for exactly `k` and returns the chunks unchanged. The first-stage ranking comes from `RankingFactory.create(mode, candidates, rrf_k)`. Nothing of a disabled technique calls out (no model, no reranker). Its keyword parameters (`mode`, `rrf_k`, `candidates`, `reranker`, `rerank_candidates`, `expander`) and properties are unchanged, so `from_settings`, `RunSettings` and the eval are not touched (ADR-136).
- **Delegating statics stay** on the service (`fuse`, `rerank_order`, `_by_id_statement`) because tests call them; the code lives in the strategy modules (`HybridRanking.by_id_statement` and `HybridRanking.fuse` are public static methods, the multi-query merge calls them).
- **Query rewriting (6.4) is not a retrieval strategy.** It needs the chat history, so it lives in `ChatService`.
- **No behaviour change.** Proven by the `chunk_id` lists of the 5 RAG-3.6 questions in the 8 combinations of mode, multi-query and rerank: byte-identical before and after (`docs/features/RAG-6.4.0/verification.md`).

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| One generic `Strategy` interface for every step | the steps do not share an input and an output; a shared state object would hold everything |
| Decorators (`MultiQuery(Rerank(Hybrid(...)))`) | the session and the distance-by-id read are shared across layers, too risky for a refactor that must not move a result |
| Helper modules without `Protocol`s | does not give "one class per technique, an empty state when disabled" |
| A package whose `__init__` re-exports the old names | ADR-119 forbids it and it invites import cycles |

## Consequences
- Positive: a new technique is a new class in its own module and one line in `__init__`, not a branch in `search`; `search` has no technique branch left.
- `service.py` is 194 lines.
- The service still owns the short session, embedding and the 503 mapping.
- Folder and names amended by ADR-141 (RAG-6.5.0): `app/services/retrievals/`, one sub-folder per technique; `ranking.py` is `hybrid_search/`, `rescoring.py` is `reranking/`, `FirstStageRanking` is `FirstStageSearch`, `Rescoring` is `Reranking`. The three extension points and the empty state of a disabled technique stand.
- HyDE (ADR-142) is the second planning strategy: `PlanningFactory` picks it, so the service's `__init__` got no switch.

## Revisit when
A technique needs a stage that none of the three points can hold (for example a filter that changes the ranking query), or a second strategy of the same point is built and the service's `__init__` grows a mode switch per technique.
