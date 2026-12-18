# RAG-6.5.0 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr · 2026-12-18

Pattern followed: `docs/features/RAG-6.4.0/plan.md` (the same kind of move: code unchanged, `git mv`, importers to full paths, a before/after proof by 40 `chunk_id` lists, one commit per requirement)
and `docs/decisions/ADR-119-api-feature-folders.md` (a feature folder across `services`, `models`, `schemas`, empty packages where a layer has nothing, as `eval`).
Branch: `chore/RAG-6.5.0-retrievals-folder`, from `main`. Runs before RAG-6.5, which is then re-planned on the new paths.

## Contract changes
- boundary: none; `/search`, `/chat/stream` and `api/openapi.json` unchanged.
- data: none. `scores.json` and `baseline.json` byte for byte (AC3).
- signature: renames in the spec; `RetrievalService` keeps every keyword parameter and every property the eval reads (`mode`, `rrf_k`, `candidates`, `rerank_candidates`, `expander`, `reranker`). Only its two stage properties are renamed, and only tests read them: `ranking` becomes `first_stage` (not `search`, the method), `rescoring` becomes `reranking`.
- generated output: none.

## Requirements (ordered, each independently verifiable; one commit each)

### R1 — Record the "before" (S)
- files: `docs/features/RAG-6.5.0/verification.md` only.
- executed how: a scratch script based on the one in `docs/features/RAG-6.4.0/verification.md` (deterministic fakes, its length-scoring reranker), changed to try `app.services.retrievals.service` first and the old path second, and to import the fakes from `tests/utils/` by the paths they have at that moment. The exact script is committed in `verification.md` and every "after" run uses that same file, so AC1's byte-for-byte claim rests on one script. The 5 questions in the 8 combinations, run in the `api` container (the image must hold `tests/`; checked first); the 40 lists, the chunk count and `git rev-parse --short HEAD` recorded. Also one follow-up question through `POST /api/v1/chat/stream` with `CHAT_QUERY_REWRITE=true` (a one-off container, `api/.env.development` untouched): the request, the `sources` event and the final event recorded (the rewrite itself is not logged, D8), repeated in R5 and R6. Only the `sources` event is compared, and the stream must end in `done`, not `error`; the `token` events are recorded but not compared (the chat answers at its default temperature). Nothing is ingested between R1 and R6 (ADR-121). Needs Docker and Ollama (bge-m3, qwen3:8b). The work ends in one draft PR in the A7 template (A4).

### R2 — The feature folder and the shared modules (M)
- files: `git mv` of `chat/retrieval/{service,chunks,strategies}.py` to `retrievals/`; new `services/retrievals/__init__.py`, `models/retrievals/__init__.py`, `schemas/retrievals/__init__.py` (docstrings only); `api/tests/unit/test_feature_layout.py` (change: `FEATURES` adds `retrievals`);
  `.claude/rules/api-project-structure.md` (change: new row, `chat/` row loses `retrieval/`, rule 1's example path; under `.claude/**`, the hook asks for confirmation); importers of the three modules (mechanical, one line each).
- layer: service folders.
- test: `test_feature_layout.py` and the existing retrieval tests pass, edited only on import lines (AC2).
- executed how: rebuild the stack, R1's script on the moved code with the techniques still in `chat/retrieval/`: lists equal.

### R3 — `hybrid_search/` and the search names (M)
- files: new `retrievals/hybrid_search/__init__.py` (docstring only, or the folder would be a namespace package and the layout test's module walk would skip it); `git mv chat/retrieval/ranking.py`, split without editing the code into `retrievals/hybrid_search/{vector,hybrid,factory}.py`; renames `FirstStageRanking`, `VectorRanking`, `HybridRanking`, `RankingFactory`, property `ranking` (to `first_stage`) per the spec, in `strategies.py`, `service.py`, `planning.py` and the tests. `TEXT_SEARCH_CONFIG` and `fuse` go with `HybridSearch` into `hybrid.py` (the FTS revision test imports the constant: its import line changes).
- test: `test_retrieval_ranking.py`, `test_retrieval_fusion.py`, `test_db_retrieval_service.py` green, only names and imports edited.
- executed how: R1's lists, vector and hybrid, everything else off: equal.

### R4 — `reranking/` and the reranking names (S)
- files: new `retrievals/reranking/__init__.py` (docstring only); `git mv chat/retrieval/rescoring.py` to `retrievals/reranking/cross_encoder.py`; `Rescoring`, `CrossEncoderRescoring`, `rescore`, property `rescoring` renamed; `RetrievalService.rerank_order` delegate keeps its name.
- test: `test_retrieval_rescoring.py` and the rerank integration tests green, names and imports only.
- executed how: R1's lists with rerank on: equal.

### R5 — `multi_query/` and `query_rewriting/` (M)
- files: new `retrievals/multi_query/__init__.py` and `retrievals/query_rewriting/__init__.py` (docstring only); `git mv chat/retrieval/planning.py` and `chat/query_expander.py` to `retrievals/multi_query/`; `chat/query_rewriter.py` to `retrievals/query_rewriting/`; importers (`main.py`, `chat/chat.py`, `eval/multi_turn_scorer.py`, `dependencies.py` and the tests, 43 files in all with R2 to R4).
- test: `test_query_expander.py`, `test_query_rewriter.py`, `test_retrieval_planning.py`, `test_main_query_expander.py`, `test_chat_service.py` green, imports and logger-name strings only.
- executed how: R1's lists with multi-query on: equal; `grep` of AC4 is empty; the chat stream with `CHAT_QUERY_REWRITE=true` answers a follow-up as before.
- risk: logger names appear in tests (`caplog`); the strings change, nothing else.

### R6 — Prove nothing moved, docs (S)
- files: `verification.md` (the "after" lists, an empty diff), docs below.
- executed how: rebuild (`docker compose up -d --build`, the image copies `app/`), `python -c "import app.services.retrievals.hybrid_search.hybrid"` in the container to show the new code runs, R1's script again: `diff` empty; `ruff check`, `ruff format --check`, `mypy`, `pytest -m "not db and not redis"`, `pytest`; `pytest tests/unit/test_feature_layout.py -v` must list the moved modules (`app.services.retrievals.hybrid_search.hybrid`, `...reranking.cross_encoder`, `...multi_query.planning`, `...query_rewriting.query_rewriter`) among its parametrized ids, so the walk still sees them; `git diff --exit-code api/eval api/openapi.json`; one `POST /api/v1/search` and one chat question.

## Docs to update in this PR
- [ ] docs/features/RAG-6.5.0/spec.md (criteria checked off), `verification.md`
- [ ] docs/ARCHITECTURE.md (repo layout row, flow 5 and the boundary rows' paths), docs/DOMAIN_GLOSSARY.md (Retrieval strategy; First-stage ranking becomes first-stage search; the "Rescoring" row is merged into the existing "Reranking" row, which lists `Reranking` and `CrossEncoderReranking` among its identifiers, one meaning per term), docs/RUNBOOK.md and docs/EVALUATION.md where they name an old path or class
- [ ] docs/decisions/ADR-141 — retrievals is a feature folder with a folder per technique; supersedes where ADR-119 puts retrieval in `chat` and where ADR-138 puts it in `chat/retrieval/`; amends the placement in ADR-137 (`query_expander`) and ADR-139 (`query_rewriter`; its "not a retrieval strategy" still holds, only the folder changes); the names; why `hybrid_search/` and not `search/`; that `schemas/chat/search.py` (the `POST /search` schemas) and `routers/search.py` stay in `chat`/flat (they reuse `chat.Question`; moving them is out of scope, C1) and `schemas/retrievals/` and `models/retrievals/` are empty on purpose, so the layout test holds
- [ ] docs/decisions/ADR-119, ADR-137, ADR-138 and ADR-139 — one line each in Consequences pointing to ADR-141

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| A rename or split changes a result | run 0 and the floor lose meaning (P2) | R1's 40 lists compared after each of R2 to R5 |
| A string rename misses a doc or a log name | stale docs (E2), a failing `caplog` test | grep for the old names at R6 (AC6) |
| Large diff (about 43 files) | hard review | one commit per requirement, `git mv` so history follows, no logic edits |

## Assumptions
- The answers to spec open questions 1 to 5. **Confirm two when signing:** question 1 (`hybrid_search/` rather than `search/` for 6.1) and question 5 (`first_stage` as the new name of the `ranking` property).
- The dependency between `chat` and `retrievals` is two-way and stays so: `retrievals/query_rewriting` reads `chat.chat_history.StoredTurn` and `chat.MAX_QUESTION_LENGTH`, while `chat` calls retrievals. ADR-141 says this as it is; moving `StoredTurn` is out of scope (C1).
- `tests/eval/*` is not collected by a plain `pytest`; its imports are checked by `mypy` (`tests` is in its `files`) and by `pytest tests/eval --collect-only` if the `eval` group is installed.
- Tests keep their file names; only imports and renamed identifiers change.
- Estimate: R1 S, R2 M, R3 M, R4 S, R5 M, R6 S.
