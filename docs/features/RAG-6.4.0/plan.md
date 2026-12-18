# RAG-6.4.0 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr · 2026-12-18

Pattern followed: `api/app/services/chat/retrieval.py` itself (the code moves unchanged), `Protocol` collaborators as in `app/core/rerank.py` and `query_expander.py`, and
`docs/decisions/ADR-119-api-feature-folders.md` and `.claude/rules/api-project-structure.md` (full module paths, an `__init__.py` with a docstring only, no re-exports). Maintainer's decision, 2026-12-18: all retriever
code goes in one folder, `api/app/services/chat/retrieval/`; the 28 importers move to the full module paths. A sub-folder inside a feature folder is new: ADR-138 records it and the rule's `chat/` row says it. The work ends in one draft PR, body in the A7 template (A4). Branch: `chore/RAG-6.4.0-retrieval-strategies`, from `main` with #35 pulled (`git pull --ff-only`).

## Contract changes
- boundary: none; `/search` and `/chat/stream` and `api/openapi.json` unchanged.
- data: none. `scores.json` and `baseline.json` must stay byte for byte (AC3).
- signature: no change to `RetrievalService`'s methods, properties or keyword parameters. Import paths change (AC2 allows that): `RetrievalService` from `app.services.chat.retrieval.service`, `RetrievedChunk` and `headings_of`
  from `...retrieval.chunks`, `TEXT_SEARCH_CONFIG` from `...retrieval.ranking`. The layout is: `retrieval/__init__.py` (docstring only), `service.py`, `chunks.py`, `strategies.py` (the `Protocol`s), `ranking.py`, `planning.py`, `rescoring.py`.
- generated output: none.

## Requirements (ordered, each independently verifiable)

### R1 — Record the "before" (S)
- files: `docs/features/RAG-6.4.0/verification.md` only.
- executed how: a scratch script outside the repo (not committed), run in the `api` container against the running stack's database with the deterministic fakes of `api/tests/utils/query_expander.py` and
  `api/tests/utils/rerank.py` (read first to confirm they are deterministic; the default `FakeReranker` scores every text 0 and so keeps the first-stage order, which proves nothing: the script uses a fake that
  reverses the pool, or scores by text length). The script text is pasted into `verification.md`, so a reviewer can repeat it: `search(q, 5)` for the 5 RAG-3.6 questions in the 8 combinations of mode, multi-query and rerank. The 40 id lists, the database's chunk count and `git rev-parse --short HEAD` are written to `verification.md`. Nothing is ingested between R1 and R6 (chunk ids change on re-ingestion, ADR-121), and nothing is changed before R1 is done.

### R2 — The folder, shared types and extension points (M)
- files: `git mv api/app/services/chat/retrieval.py api/app/services/chat/retrieval/service.py`; new `retrieval/__init__.py` (docstring only), `retrieval/chunks.py` (`RetrievedChunk`, `headings_of`, the row type) and
  `retrieval/strategies.py` (the `Protocol`s of the three extension points); the 28 imports of the old path in `api/app` and `api/tests` change to the full module paths (a mechanical, one-line change each, in one commit with the move);
  `.claude/rules/api-project-structure.md` (change: the `chat/` row names `retrieval/`, and rule 1's example path `app/services/chat/retrieval.py` becomes `app/services/chat/retrieval/service.py`; it is under `.claude/**`, so the hook asks for confirmation). The line count of `service.py` after the moves is estimated here: AC5 is under 200 lines (maintainer, 2026-12-18); if that cannot be reached without a design change, stop and raise it before R3 (B4, F2). The short session stays in `RetrievalService`.
- test: the existing retrieval tests pass; the only edits to them are import lines (AC2); `tests/unit/test_feature_layout.py` still passes.
- executed how (also): rebuild the stack (`docker compose up -d --build`) and rerun R1's script on the moved code (its import becomes `app.services.chat.retrieval.service`; both versions of the script are in `verification.md`) for the `vector` and `hybrid` lists with everything off; equal; commit hash recorded.
- executed how: `uv --directory api run pytest tests/unit tests/integration/db/test_db_retrieval_service.py tests/unit/test_revision_chunks_fts.py`.

### R3 — First-stage strategies (M)
- files: `api/app/services/chat/retrieval/ranking.py` (new: `VectorRanking`, `HybridRanking`, the SQL statements, `TEXT_SEARCH_CONFIG` and `fuse` moved with them; `RetrievalService.fuse` and `RetrievalService._by_id_statement` stay as delegating static methods, because tests call them; `HybridRanking` owns the statement as a public static method `by_id_statement`, which `MultiQueryPlanning` calls; the service's `_by_id_statement` only delegates to it).
- test: `test_retrieval_fusion.py`, `test_db_retrieval_service.py` unchanged and green; a small unit test that `from_settings` builds `VectorRanking` for `vector` and `HybridRanking` for `hybrid`.
- executed how: R1's `vector` and `hybrid` lists with multi-query and rerank off: equal.

### R4 — Query planning strategy (M)
- files: `api/app/services/chat/retrieval/planning.py` (new: `MultiQueryPlanning` with `_variant_queries` and `_fuse_variants` moved in); `retrieval/service.py`: `__init__` and `from_settings` keep their `reranker=` and `expander=` keyword parameters unchanged (tests, `dependencies.py` and the eval fixture call them); the service builds `MultiQueryPlanning`
  and `CrossEncoderRescoring` inside, only when the matching argument is not `None`, and keeps the `expander` and `reranker` properties.
- test: `test_retrieval_multi_query.py`, `test_retrieval_provider.py` and the multi-query integration tests unchanged and green (the 503 and no-question-in-the-log tests among them cover the spec's error edge case); a test that off builds none.
- executed how: R1's lists with multi-query on: equal.

### R5 — Rescoring strategy (S)
- files: `api/app/services/chat/retrieval/rescoring.py` (new: `CrossEncoderRescoring` with the rerank call and `rerank_order` moved in; `RetrievalService.rerank_order` delegates); does nothing while `RETRIEVAL_RERANK` is off.
- test: `test_retrieval_rerank_order.py` and the rerank integration tests unchanged and green; a test that with `RETRIEVAL_RERANK` off no rescoring is built and no reranker is called (AC4).
- executed how: R1's lists with rerank on: equal; all 40 compared with `diff`.

### R6 — Prove nothing moved (S)
- files: `verification.md` (the "after" lists and the diff, empty), the gate outputs.
- executed how: before every "after" run (R3, R4, R5, R6) `docker compose up -d --build` (the `api` image copies `app/` and has no source volume, so without a rebuild the old code would run; the database volume survives, no re-ingestion), then
  `docker compose exec api python -c "import app.services.chat.retrieval.ranking"` to show the new code is loaded, and the commit hash next to each list set. Then `uv --directory api run ruff check .`, `ruff format --check .`, `mypy`, `pytest -m "not db and not redis"`, `pytest`; `git diff --exit-code api/eval api/openapi.json`; stack up and one `POST /api/v1/search`
  and one chat question answered, as before.
- risk: `retrieval/service.py` under 200 lines (AC5); the session handling does not move (the spec keeps it in the service). If the count cannot be met, stop and report (B4).

## Docs to update in this PR
- [x] docs/features/RAG-6.4.0/spec.md (acceptance criteria checked off) and `verification.md`
- [x] docs/ARCHITECTURE.md (repo layout row: the `retrieval/` folder of `services/chat/`; flow 5 names the three extension points)
- [x] docs/DOMAIN_GLOSSARY.md (Retrieval strategy, First-stage ranking, Query planning, Rescoring)
- [x] docs/decisions/ADR-138 (strategy per technique, three extension points, an empty state when a technique is disabled, one `retrieval/` folder with a docstring-only `__init__`, logger names follow the new module paths, the three extension points are recorded as decided, no re-export, importers use the full paths)

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| A moved line changes a result (a pool size, an order, a tie) | run 0 and the floor lose meaning (P2) | R1's 40 id lists before, compared after each of R3, R4, R5 |
| `_ranked_rows` and `_by_id_statement` are shared by hybrid and multi-query | moving one breaks the other | R3 before R4, and the integration tests after each |
| A large diff | hard review | one commit per requirement, code moved without edits |

## Assumptions
- The spec's open questions 1 and 2. Complexity: R1 S, R2 S, R3 M, R4 M, R5 S, R6 S; about a day.
- 6.4 starts after this is merged, and its ADR is ADR-139.
