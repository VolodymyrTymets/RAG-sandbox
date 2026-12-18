---
description: Where a module goes in the FastAPI app - feature folders under services, models and schemas (ADR-119).
paths:
  - "api/app/**"
  - "api/tests/**"
---

# API project structure

`app/services/`, `app/models/` and `app/schemas/` are split by feature, with the same folder names in all three.

| Folder | What belongs there |
|--------|--------------------|
| `auth/` | sign-in, passwords, tokens, accounts, roles, profiles |
| `files/` | uploaded files and their checks |
| `embedding/` | ingestion of the corpus: documents, chunks, chunking, the `document.added` event, and storing embeddings |
| `chat/` | chat sessions and messages, prompt, answering, and `retrieval/`, the search and one module per technique (ADR-138) |
| `eval/` | evaluation: the golden dataset (schema, file, drafting, review), the retrieval scores (`RetrievalScorer`), the multi-turn set with its scorer and review (`MultiTurnDatasetFile`, `MultiTurnScorer`, `MultiTurnReviewer`, ADR-139, ADR-140) and the answer scores (`AnswerScorer`, `ChatAnswerer`; Ragas is only in test code, ADR-130), and the score history with its regression check (`ScoreHistoryFile`, `ScoreRegression`, ADR-131) and run 0 (`Baseline`, `BaselineBuilder`, `BaselineFile`, ADR-133). No model yet |

1. **A new module goes in its feature's folder**, named after what it does: `app/services/chat/retrieval/service.py`.
2. **Only cross-cutting modules stay at the top of a package:** `services/health.py`, `schemas/health.py`,
   `models/system.py`. Code with no feature and no business rule belongs in `app/core/`.
3. **Imports use the full module path** (`from app.services.auth.tokens import TokenService`). A feature
   `__init__.py` holds a docstring only: a re-export there invites import cycles.
4. **Models are the exception:** `app/models/__init__.py` imports every model and lists it in `__all__`. A model
   missing from it is missing from `Base.metadata`, so Alembic does not see its table.
5. **A new feature folder** needs a line in the table above and in `FEATURES` in `tests/unit/test_feature_layout.py`.
   A new top-level module needs an entry in `TOP_LEVEL_MODULES` there.
6. **Not split by feature:** `routers/`, `core/`, `cli/`, `seeds/`, `workers/` and `tests/`. A router file keeps the
   feature's name (`routers/account.py`).
