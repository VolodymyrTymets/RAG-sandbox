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
| `chat/` | chat sessions and messages, prompt, answering (the `POST /search` schemas stay here too, `schemas/chat/search.py`), in `services/chat/tracing/` what the route and the turn graph report to the Langfuse trace: `TurnTrace` and `TraceObserver` (RAG-6.10, ADR-148), in `services/chat/chat_history/` the stored chats: `ChatHistoryService`, `ChatHistoryTurnsService` and `ChatMemory` (RAG-6.12, ADR-150), and in `services/chat/long_term_memory/` the user's long-term memories: `MemoryRecall`, `MemoryManager`, `MemoryExtractor`, `MemoryWriter` and `TurnConsumerService` (RAG-6.13, ADR-151) |
| `retrievals/` | the search (`service.py`, `chunks.py`, `strategies.py`, `planning.py`, `fused_planning.py`, `reranking_factory.py`) and one sub-folder per technique, named after its scope task (ADR-141): `hybrid_search/` (6.1, with the vector baseline), `reranking/` (6.2), `multi_query/` (6.3), `query_rewriting/` (6.4), `hyde/` (6.5), `self_query/` (6.6), `mmr/` (6.7), `small_to_big/` (6.8), `contextual_retrieval/` (6.9), `corrective/` (6.10: the chunk grader and the query reformulator), `graph_rag/` (6.11: the question's entities, the Neo4j reader and the graph planning, ADR-149). No models or schemas: those two packages are empty on purpose |
| `eval/` | evaluation: the golden dataset (schema, file, drafting, review), the retrieval scores (`RetrievalScorer`), the multi-turn set with its scorer and review (`MultiTurnDatasetFile`, `MultiTurnScorer`, `MultiTurnReviewer`, ADR-139, ADR-140) and the answer scores (`AnswerScorer`, `ChatAnswerer`; Ragas is only in test code, ADR-130), and the score history with its regression check (`ScoreHistoryFile`, `ScoreRegression`, ADR-131), the search through the turn graph (`GraphSearcher`, RAG-6.10.a) and run 0 (`Baseline`, `BaselineBuilder`, `BaselineFile`, ADR-133). No model yet |

1. **A new module goes in its feature's folder**, named after what it does: `app/services/retrievals/service.py`. A retrieval technique is a sub-folder of `retrievals/` with its own docstring-only `__init__.py`.
2. **Only cross-cutting modules stay at the top of a package:** `services/health.py`, `schemas/health.py`,
   `models/system.py`. Code with no feature and no business rule belongs in `app/core/`.
3. **Imports use the full module path** (`from app.services.auth.tokens import TokenService`). A feature
   `__init__.py` holds a docstring only: a re-export there invites import cycles.
4. **Models are the exception:** `app/models/__init__.py` imports every model and lists it in `__all__`. A model
   missing from it is missing from `Base.metadata`, so Alembic does not see its table.
5. **A new feature folder** needs a line in the table above and in `FEATURES` in `tests/unit/test_feature_layout.py`.
   A new top-level module needs an entry in `TOP_LEVEL_MODULES` there. `app/graph/` is not split by feature, so it is
   checked by its own test in that file (it holds exactly `state`, `nodes`, `graph` and the package `memory`, whose modules are listed there too), not by `TOP_LEVEL_MODULES`.
6. **Not split by feature:** `routers/`, `core/`, `prompt/`, `cli/`, `seeds/`, `workers/`, `graph/` and `tests/`. `prompt/` (RAG-7.5, ADR-154) holds the prompts as `Prompt` values in `chat.py`, `retrieval.py`, `embedding.py`, `memory.py` and `eval.py` beside `prompt.py`; it imports nothing from `app.services`, `app.graph` or `app.routers`, which `test_feature_layout.py` checks, and no prompt wording stays outside it. A router file keeps the
   feature's name (`routers/account.py`). `graph/` (RAG-6.10, ADR-148; RAG-6.12, ADR-150) holds the chat turn as a LangGraph graph and the conversation graph around it: `state.py`,
   `nodes.py`, `graph.py` and `memory/` (`nodes.py`, `summarize/summarizer.py` and `summarize/utils/`: the token budget, summary writer and task set, per-chat locks). It is a deliberate exception to rules 1 and 2, chosen by the maintainer; `api-service-classes.md`
   applies to it, so its steps are methods of a class.
