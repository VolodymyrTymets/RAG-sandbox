# RAG-6.5 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr · 2026-12-19

Re-planned on 2026-12-18 for the layout RAG-6.5.0 merged (ADR-141, PR #40): HyDE is a technique sub-folder, `app/services/retrievals/hyde/`, named after its scope task. Its ADR is 142. Needs `/analyze` again before signing.

**Decided by the maintainer (2026-12-19, spec open question 1):** HyDE *fuses* the passage's ranking with the question's by RRF; it does not replace the question's search with the passage's, as the HyDE paper does. The question stays as a guard against a bad passage and the audited merge is reused.

Pattern followed: `docs/features/RAG-6.3/plan.md`, `api/app/services/retrievals/multi_query/planning.py` (`MultiQueryPlanning`: a query-planning strategy that
returns extra queries and fuses their rankings, distance read against the question, ADR-137/138; ADR-138 names HyDE as fitting this point), `retrievals/hybrid_search/factory.py`
(`SearchFactory`: the factory that keeps the service free of per-technique branches) and `retrievals/multi_query/query_expander.py` (a local-model client behind a `Protocol`,
temperature 0, 503 and no fallback, no text in logs). New: `FusedPlanning` (a base shared by two techniques) and `PlanningFactory`, recorded in ADR-142.
Branch: `feat/RAG-6.5-hyde`, from `main` at the merge of #40.

## Contract changes
- boundary: none for clients. `/search` and `/chat/stream` keep their shapes; `api/openapi.json` unchanged.
- data: none, no migration. `scores.json` / `baseline.json` must not change (AC8).
- config: `RETRIEVAL_HYDE` (bool, default false), not in run 0's frozen list. `Settings` refuses it together with `RETRIEVAL_MULTI_QUERY`.
- signature: `RetrievalService.__init__` and `from_settings` gain `hyde: PassageGenerating | None = None`; `from_settings` raises `RuntimeError` when the
  setting and the object disagree (ADR-136). `RunSettings` gets `hyde: bool = False`, left out of the JSON while default.
- generated output: none.

## Requirements (ordered, each independently verifiable)

### R0 — Experiment before any code (S)
- files: `docs/features/RAG-6.5/verification.md` only.
- executed how: with the 5 RAG-3.6 sample questions (not the golden dataset, nothing is tuned on it), call the real `qwen3:8b` via
  `create_chat_model(settings, temperature=0)` for a passage; record the passages, one call's time, `ollama ps` (no second model copy, P4), and in
  10 calls how often the reply is blank. Also run the 5 questions through `HybridSearch.rank(...)` with the passage as the keyword query: does a
  100-word text still give a usable `tsquery` and time? Also capture, on `main` before any edit, the 40 `chunk_id` lists (5 questions x 8 combinations of mode, multi-query, rerank, with the fakes RAG-6.5.0 used) for AC1.
- gate: more than 2 of 10 blank, a second model copy, or a keyword query that errors or takes seconds: stop and report (B4).

### R1 — Setting (S)
- files: `api/app/config.py` (change: `retrieval_hyde: bool = False`; a model validator refusing it with `retrieval_multi_query`), `api/.env.example`,
  `api/.env.development.example` (change: commented default).
- layer: config.
- test: `api/tests/unit/test_config.py` (change: default off; both on raises a `ValidationError` naming both settings).
- executed how: `Settings()` printed from the `api` container with and without the variables; both on fails.
- risk: none.

### R2 — `HypotheticalPassage` (M)
- files: `api/app/services/retrievals/hyde/__init__.py` (new, docstring only, ADR-119), `api/app/services/retrievals/hyde/passage.py` (new: class `HypotheticalPassage` with async `generate(question) -> str`,
  a `Protocol` `PassageGenerating`, `PassageUnavailable`, static `clean(text, limit)`, module constant `PASSAGE_LIMIT = 1000` (not read from `settings.chunk_size`, so a future `CHUNK_SIZE` change cannot move HyDE's input),
  constant `PROMPT` saying the docs are NestJS's and asking for one short passage as the docs would write it, no hedging; `from_settings(settings)` returns it or `None` while off, built on `create_chat_model(settings, temperature=0)`),
  `api/tests/utils/hypothetical_passage.py` (new: `FakePassageGenerator`, named after its service as `query_expander.py` is).
- layer: service (a class, `api-service-classes.md`).
- test: `api/tests/unit/test_hypothetical_passage.py` (new, fake model at the boundary): `clean` trims, and a 1001-character reply is cut to at most 1000 at a word boundary; blank is
  `PassageUnavailable`; an unreachable model, a reply whose content is not a string, and one that is empty after `clean` all map to it; the prompt holds the question; the log holds no question or passage text (D8).
  `tests/unit/test_feature_layout.py` stays green with the new module (87 ids today, one more).
- executed how: the real generator on the 5 sample questions in the `api` container, passages read by a person (not asserted).
- risk: structured output vs plain text, and qwen3 "thinking" text in the reply: library API checked with Context7 and the installed `langchain-ollama` source first (D4); R0 shows the real reply shape.

### R3 — HyDE planning, the factory and the service (M)
- files:
  - `api/app/services/retrievals/planning.py` (new, beside `service.py` and `strategies.py` because it joins two techniques: the shared `FusedPlanning` base that holds the merge now in `MultiQueryPlanning.merge`, moved without logic edits; and `PlanningFactory.create(expander, hyde, embed, ranking, rrf_k)`,
    as `SearchFactory.create` does for the first stage: HyDE when `hyde` is given, else `MultiQueryPlanning` (with no expander it is the empty state); both given raises `ValueError`, so a service built directly cannot drop a technique silently, D5).
  - `api/app/services/retrievals/multi_query/planning.py` (change: `MultiQueryPlanning(FusedPlanning)`, only `queries` stays).
  - `api/app/services/retrievals/hyde/planning.py` (new: `HydePlanning(generator, embed, ranking, rrf_k)` whose `queries` returns the one `(passage, vector)`, 503 on `PassageUnavailable`).
  - `api/app/services/retrievals/service.py` (change: a `hyde` parameter and property; `_planning = PlanningFactory.create(...)`, so `__init__` gains no branch and ADR-138 stands as written; `from_settings` check).
- layer: service. The `QueryPlanning` Protocol is unchanged.
- test: `api/tests/unit/test_retrieval_planning.py` (change: `HydePlanning` returns one query, none when off, 503 on `PassageUnavailable`; merge shared; the factory raises when given both an expander and a generator);
  `api/tests/integration/db/test_db_retrieval_service.py` (change, new tests, Docker): AC1 off means the generator is never called and the lists equal the old ones in both modes;
  AC2 a chunk only the passage finds is returned; AC3 distances are the question's and the smallest still gates the chat; soft-deleted chunks never appear;
  AC5 a raising fake gives `ServiceUnavailableError`; AC7 the reranker fake gets the original question.
- executed how: the 40 `chunk_id` lists of R0, byte-identical after `planning.py` moves with HyDE off (AC1, the guard for the shared merge), then HyDE on (needs Docker and Ollama; the rerank ones use the fake reranker as in RAG-6.5.0).
- risk: the shared `merge` touches the multi-query path: the 40 lists are the guard.

### R4 — Wiring and recording (M)
- files: `api/app/main.py` (change: `app.state.hypothetical_passage = HypotheticalPassage.from_settings(settings)`), `api/app/dependencies.py` (change: pass it),
  `api/app/schemas/eval/score_history.py` (change: `hyde`, default off, left out while default), `api/tests/utils/eval/run_settings.py` (change: read it from the service; `describe` adds "HyDE" only when on),
  `api/tests/eval/conftest.py` (change: build the generator for the fixture).
- layer: provider, schema, test utils.
- test: `api/tests/unit/test_main_hypothetical_passage.py` (new, as `test_main_query_expander.py`); `test_retrieval_provider.py` (change: off gives none, on gives the app-state one, a mismatch raises);
  `test_run_settings.py` / `test_eval_run_settings.py` (change: key absent while default, present when on); `test_committed_scores.py` and `test_baseline_file.py` still pass on the real files (AC8).
- executed how: one-off `api` container with `RETRIEVAL_HYDE=true` and `RETRIEVAL_RERANK=false` (nothing edited in `api/.env.development`; the stack's env turns rerank on and no `llama-server` runs, which is a designed 503): `POST /api/v1/search` for the 5 samples on and off; the off-topic chat question answers "not found in the docs";
  one covered question is answered; AC5: `OLLAMA_LLM` on a dead port with `OLLAMA_EMB` left alone (as RAG-6.3 did, so the question's own embedding works and only the passage fails), `/search` is 503 `SERVICE_UNAVAILABLE` and the log names the generator and the error class; request and response go in `verification.md` (B5); logs searched for question and passage text (D8); time of a search with and without; `ollama ps` (P4). The image is rebuilt first (it has no source volume).
- risk: the eval fixture needs a chat model when on; the retrieval-only run itself stays 6.5.a's.

## Docs to update in this PR
- [ ] docs/features/RAG-6.5/spec.md (criteria checked off), `verification.md` (R0 and the runs)
- [ ] docs/ARCHITECTURE.md — repo layout row (`planning.py` added to the feature folder's files, `hyde/` (6.5) to the sub-folder list), the boundary row "API to Ollama for a hypothetical passage", a line in flow 5, and its last sentence ("query planning (multi-query, in `multi_query/`)") made true again (E2)
- [ ] docs/DOMAIN_GLOSSARY.md — HyDE, hypothetical passage; the "Query planning" row ("HyDE would be another") and the "Retrieval strategy" row (`hyde/`) updated (E2)
- [ ] `.claude/rules/api-project-structure.md` — `planning.py` added to the feature folder's files, and `hyde/ (6.5, not built yet)` becomes `hyde/ (6.5)`; `.claude/**` is an ask-first path, so the human confirms that edit
- [ ] docs/decisions/ADR-142 — HyDE fused with the question, no fallback, exclusive with multi-query, and `PlanningFactory` + `FusedPlanning`: how the factory keeps `__init__` branch-free and answers ADR-138's "revisit when"
- [ ] docs/decisions/ADR-138 and ADR-141 — one line each in Consequences pointing to ADR-142
- [ ] docs/RUNBOOK.md (how to switch on, what a 503 means), docs/EVALUATION.md (built, not yet measured; row comes with 6.5.a)

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| A long passage is a poor keyword query in `hybrid`, or the passage drifts off the corpus | HyDE scores below hybrid, as multi-query did | R0: read the 5 passages and the keyword ranking before coding |
| The shared `merge` changes the multi-query or baseline path | P2: run 0 invalid | R3 before/after id lists in all 8 combinations |
| One more chat-model call per search (3 to 4 s) with `qwen3:8b` resident on 16 GB | slower chat; swap (P4) | R0 timing and `ollama ps`; stated in the ADR |

## Assumptions
- Fuse, not replace: decided, see above.
- `retrievals/planning.py` holds the two pieces that serve more than one technique (`FusedPlanning`, `PlanningFactory`); every technique's own code stays in its folder (ADR-141).
- The passage is embedded with `aembed_query`: bge-m3 has no query/document prefix, and ADR-137 did the same.
- Plain-text reply from the model at temperature 0, not structured output (one passage, nothing to parse); R0 confirms.
- Estimate: R0 S, R1 S, R2 M, R3 M, R4 M, docs S.
