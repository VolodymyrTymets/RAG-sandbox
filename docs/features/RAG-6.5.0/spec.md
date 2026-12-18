# RAG-6.5.0 — Retrievals feature folder: one folder per technique, names that match the scope tasks

## Problem
All retrieval code sits in `api/app/services/chat/retrieval/` (one module per kind of stage) and in two loose files of `chat/` (`query_expander.py`,
`query_rewriter.py`). A reader looking for "reranking" (task 6.2) finds `rescoring.py`; for "hybrid search" (6.1) finds `ranking.py`; for multi-query (6.3)
finds `planning.py` plus a file in another folder. HyDE (6.5) would be a fourth place. Maintainer, 2026-12-18: organise the retrieval code better before
6.5; everything goes in `services/retrievals/<technique of the scope task>/` (for example `retrievals/hyde/`), the names must match the tasks
(`Rescoring` is Reranking from 6.2, ranking is search from 6.1), and the query expander and the query rewriter each get their own folder.

## Goal / business value
Goal 1 (learn each technique: a technique is one folder named as the scope task, readable at a glance) and goal 3 (the next technique is a new folder).
A chore: no behaviour change, so run 0 and the floor stay valid (P2).

## Scope
- in: a new feature folder `app/services/retrievals/` (with empty `models/retrievals/` and `schemas/retrievals/`, as `eval` has, so the layout test holds);
  the shared pieces at its top (`service.py`, `chunks.py`, `strategies.py`); one sub-folder per technique, below; the renames below; every importer; the layout test,
  the structure rule, the docs; an ADR that supersedes the placement in ADR-119 and the folder in ADR-138.
- **out (explicit):** any change of results, defaults, setting names (`RETRIEVAL_*`, `CHAT_QUERY_REWRITE`), error behaviour, logs other than logger names, the public
  `search(question, k)`, `RunSettings` and `scores.json` / `baseline.json`, the golden dataset, HyDE itself (6.5), renaming `QueryPlanning`, `RetrievalService`, `core/rerank.py` or test file names, a new dependency.

## Target layout (assumed, see open questions)
| Path under `app/services/retrievals/` | Holds | Task |
|------|-------|------|
| `service.py`, `chunks.py`, `strategies.py` | `RetrievalService`, `RetrievedChunk`, the `Protocol`s | shared |
| `hybrid_search/` (`vector.py`, `hybrid.py`, `factory.py`) | `VectorSearch` (baseline of run 0), `HybridSearch`, `SearchFactory`; was `ranking.py` | 6.1 |
| `reranking/` (`cross_encoder.py`) | `CrossEncoderReranking`; was `rescoring.py` | 6.2 |
| `multi_query/` (`planning.py`, `query_expander.py`) | `MultiQueryPlanning`, `QueryExpander` | 6.3 |
| `query_rewriting/` (`query_rewriter.py`) | `QueryRewriter`; still used by `ChatService` (ADR-139) | 6.4 |
| `hyde/` | created by 6.5 | 6.5 |

Renames: `FirstStageRanking` to `FirstStageSearch`, `VectorRanking` to `VectorSearch`, `HybridRanking` to `HybridSearch`, `RankingFactory` to `SearchFactory`,
`Rescoring` to `Reranking` (its method `rescore` to `rerank`), `CrossEncoderRescoring` to `CrossEncoderReranking`, and the two stage properties of `RetrievalService`:
`rescoring` to `reranking`, `ranking` to `first_stage` (not `search`: the service already has the method `search`). `Reranker` (the HTTP client in `core/rerank.py`) keeps its name.

## Acceptance criteria
- [x] AC1 For the 5 RAG-3.6 sample questions, the `chunk_id` lists of `search(q, 5)` are byte-identical before and after in all 8 combinations of mode, multi-query and rerank.
- [x] AC2 A test changes only import paths, renamed identifiers (classes, properties, methods) and logger-name strings; no assertion is added, removed or weakened (B3).
- [x] AC3 `RetrievalService.mode`, `rrf_k`, `candidates`, `rerank_candidates`, `expander`, `reranker`, `from_settings(...)` and its `RuntimeError`s keep their values; `scores.json` and `baseline.json` stay byte for byte.
- [x] AC4 No module of `app/services/chat/` is a retrieval module any more: `grep -r "services.chat.retrieval\|chat.query_expander\|chat.query_rewriter" api` finds nothing in code; `chat/` keeps chat, history, prompt and sources.
- [x] AC5 Every importer uses the full module path; each `__init__.py` holds a docstring only (ADR-119); no compatibility module at an old path.
- [x] AC6 `tests/unit/test_feature_layout.py` lists `retrievals`; the structure rule's table and rule 1 example name it; the old names (`Rescoring`, `FirstStage*Ranking`, `RankingFactory`) appear in no code or live doc (older plans, ADRs and verification files keep them).
- [x] AC7 `ruff`, `format`, `mypy`, the unit suite and `pytest` pass; `api/openapi.json` is unchanged.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| Logger names | follow the new module paths (as ADR-119, ADR-138); tests that name a logger change that string only | precedent |
| Old ADRs, plans and verification files cite old paths | left as written (historical); only live docs change | ADR-119 precedent |
| Query rewriting is not a retrieval strategy (ADR-139) | it lives in `retrievals/query_rewriting/` for the folder-per-technique rule but is still called by `ChatService`, not by `RetrievalService`; the dependency is two-way and stays so (the rewriter reads `chat.chat_history.StoredTurn`, chat calls it) | maintainer, 2026-12-18 |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Folder for 6.1: `hybrid_search/` (the task's name) holding the vector baseline too, or `search/`? | `hybrid_search/`: `search/` collides with `POST /search` and the glossary term "Search" | yes, a glance |
| 2 | `retrievals/` plural, a sibling of `chat/` (not inside it)? | yes, as written | no |
| 3 | Rename `QueryPlanning` / `MultiQueryPlanning` too? | no, nobody named them; the folder says the technique | no |
| 4 | Test file names (`test_retrieval_ranking.py`, ...)? | unchanged (C1) | no |
| 5 | Name of the renamed `ranking` property (`search` collides with the method)? | `first_stage`, matching `FirstStageSearch` | yes, a glance |
