# RAG-6.4.0 — Split RetrievalService by technique (strategy pattern)

## Problem
`api/app/services/chat/retrieval.py` (about 350 lines; it becomes the folder `retrieval/`) holds the vector ranking, the keyword ranking, hybrid fusion, multi-query and reranking in one class.
Every technique added so far (6.1, 6.2, 6.3) put branches in `search`. Maintainer comment, 2026-12-18: it is too big and mixes techniques; split each
technique into its own strategy, move its code there, and apply it only when it is enabled. 6.4 and later (6.5 HyDE and others) would otherwise grow it again.

## Goal / business value
Goal 1 (each technique is one readable class, so what it does is visible) and goal 3 (the next technique is a new class, not a new branch). A chore: no
behaviour change, so run 0 and the floor stay valid (P2).

## Scope
- in: three extension points, each a `Protocol` with one class per technique: the first-stage ranking (`vector`, `hybrid`), query planning (`multi-query`: which queries are searched, each with its text and vector; HyDE, 6.5, fits the same point), and the
  second-stage rescoring (`rerank`); the code of each technique moves into its class; `from_settings` builds only the enabled ones; `RetrievalService` keeps the
  shared work (embedding, the short session, mapping rows to chunks, errors to 503); an ADR; docs.
- **out (explicit):** any change of results, defaults, settings names, error behaviour, the public `search(question, k)`, `RunSettings` and its recorded values,
  `scores.json`, `baseline.json`, the golden dataset; query rewriting (6.4); a new technique; a new dependency.

## Acceptance criteria
- [x] AC1 For the 5 RAG-3.6 sample questions, the `chunk_id` lists of `search(q, 5)` are equal before and after, in `vector` and `hybrid`, each with multi-query and rerank off and on
      (on, with a fake expander and a fake reranker).
- [x] AC2 No test assertion is edited, weakened or deleted (B3); a test may change its import path or the name of the object it builds, nothing else.
- [x] AC3 `RetrievalService.mode`, `rrf_k`, `candidates`, `rerank_candidates`, `expander`, `reranker`, `from_settings(...)` and its `RuntimeError` on a disagreeing setting keep their
      signatures and values, so the eval's `RunSettings` and `scores.json` / `baseline.json` stay byte for byte.
- [x] AC4 A technique that is off returns an empty state and calls nothing: with multi-query off the planning plans no query and merges nothing, with rerank off the rescoring returns the pool unchanged; no expander or reranker is touched, and `RetrievalService` has no `if technique is None` branch.
- [x] AC5 All retriever code is in the folder `api/app/services/chat/retrieval/`, each strategy class in its own module, and `retrieval/service.py` is under 200 lines (maintainer, 2026-12-18; the short session stays in the service); met: 194.
- [x] AC6 `ruff`, `format`, `mypy`, the unit suite and `pytest` pass; `api/openapi.json` is unchanged.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| Old imports `from app.services.chat.retrieval import ...` | the 28 importers use the full paths of the new modules (`retrieval.service`, `retrieval.chunks`, `retrieval.ranking`); `retrieval/__init__.py` holds a docstring only, no re-export (ADR-119) | maintainer, 2026-12-18 |
| `RetrievalService.fuse` and `rerank_order` are called by tests | stay as static methods with the same names, delegating to the strategy code | assumption |
| Unreachable Ollama, Postgres or reranker | the same 503s, the same log lines (class only, never the question) | ADR-110, ADR-135, ADR-137 |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Three extension points (rank, plan, rescore) or one list of steps? | three: the steps differ in input and output (rows, queries, a reordered list); decided by the maintainer's signature | no |
| 2 | Is query rewriting (6.4) a strategy here? | no: it needs the chat history and lives in `ChatService` | no |
