# ADR-141 — `retrievals/` is a feature folder, with one sub-folder per technique named after its scope task

- **Date:** 2026-12-18
- **Status:** accepted
- **Deciders:** maintainer (instruction of 2026-12-18; signed plan of RAG-6.5.0)
- **Ticket:** RAG-6.5.0

## Context
ADR-119 put retrieval inside `chat/`; ADR-138 gave it a folder, `chat/retrieval/`, with one module per kind of stage (`ranking.py`, `planning.py`, `rescoring.py`). The query expander (ADR-137) and the query rewriter (ADR-139) sat loose in `chat/`. A reader looking for reranking (task 6.2) found `rescoring.py`, for hybrid search (6.1) `ranking.py`, and multi-query (6.3) was split over two folders. HyDE (6.5) would have been a fourth place.

## Decision
- **A feature folder `retrievals/`** next to `chat/` in `app/services/`, with empty `app/models/retrievals/` and `app/schemas/retrievals/` so the layout test (`FEATURES`) holds, as for `eval`. This replaces ADR-119's placement of retrieval in `chat` and ADR-138's folder `chat/retrieval/`.
- **The shared part stays at its top:** `service.py` (`RetrievalService`), `chunks.py`, `strategies.py` (the three `Protocol`s).
- **One sub-folder per technique, named after its scope task,** each with a docstring-only `__init__.py` (without it the folder is a namespace package and the layout test's module walk skips it): `hybrid_search/` (6.1: `vector.py`, `hybrid.py`, `factory.py`), `reranking/` (6.2: `cross_encoder.py`), `multi_query/` (6.3: `planning.py`, `query_expander.py`), `query_rewriting/` (6.4: `query_rewriter.py`). HyDE (6.5) will add `hyde/`.
- **`hybrid_search/`, not `search/`:** `search` is already the `POST /search` route and a glossary term (the retrieval step as a whole). The vector baseline of run 0 lives in the same folder, because it is what hybrid builds on.
- **Names follow the tasks:** `FirstStageRanking`, `VectorRanking`, `HybridRanking`, `RankingFactory` became `FirstStageSearch`, `VectorSearch`, `HybridSearch`, `SearchFactory`; `Rescoring`, `CrossEncoderRescoring` and the method `rescore` became `Reranking`, `CrossEncoderReranking` and `rerank`. The two stage properties of `RetrievalService` became `first_stage` (not `search`, which is its method) and `reranking`. `QueryPlanning` and `MultiQueryPlanning` are unchanged: nobody named them and the folder says the technique. `Reranker` (the HTTP client in `core/rerank.py`) is unchanged.
- **The glossary has one term for it:** the "Rescoring" row was merged into "Reranking".
- **Not moved:** the schemas of `POST /search` (`schemas/chat/search.py`) and `routers/search.py` stay in `chat` and flat (they reuse `chat.Question`; moving them is out of scope).
- **Query rewriting is still not a retrieval strategy** (ADR-139): `ChatService` calls it, `RetrievalService` does not. It sits in `retrievals/query_rewriting/` because the folder rule is one folder per technique.
- **The dependency between `chat` and `retrievals` is two-way and stays so:** `chat` calls retrieval and the rewriter, and `query_rewriting` reads `chat.chat_history.StoredTurn` and `schemas.chat.chat.MAX_QUESTION_LENGTH`. There is no import cycle at module level; ADR-119 allows features to import each other. Moving `StoredTurn` is out of scope.
- **No behaviour change.** Proven by the `chunk_id` lists of the 5 RAG-3.6 questions in the 8 combinations of mode, multi-query and rerank, byte-identical before and after each requirement (`docs/features/RAG-6.5.0/verification.md`), and by the `sources` event of one chat follow-up with query rewriting on.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| `search/` for task 6.1 | collides with `POST /search` and the glossary's "Search" |
| A property `search` for the first stage | `RetrievalService` already has the method `search` |
| Keep `chat/retrieval/` and only rename | the maintainer asked for a folder per technique, and for the expander and the rewriter to leave `chat/` |
| Rename `QueryPlanning` too | not asked, and the folder names the technique |
| Re-export old names from `chat/` | ADR-119: no compatibility modules, only this repo imports them |

## Consequences
- Positive: a technique is one folder named as its scope task; HyDE is a new folder, `retrievals/hyde/`.
- Accepted cost: 43 files changed their imports; older ADRs, plans and verification files keep the old paths and names as they were written.
- Logger names follow the new module paths (`app.services.retrievals...`); no test names one.
- Two empty packages (`models/retrievals/`, `schemas/retrievals/`) exist only for the layout test.
- `hyde/` and the two shared modules `planning.py` and `fused_planning.py` were added by ADR-142.

## Revisit when
A second technique of the same stage is built (a second first-stage search, a second reranker), or `StoredTurn` moves and the two-way dependency can become one-way.
