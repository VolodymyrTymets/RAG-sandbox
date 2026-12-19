# RAG-6.6 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr · 2026-12-19

Pattern followed: `docs/features/RAG-6.5/plan.md` (HyDE): a `QueryPlanning` strategy in its own folder (`api/app/services/retrievals/hyde/`), built by
`PlanningFactory`, sharing `FusedPlanning` (RRF, distance read against the question). The model client follows `multi_query/query_expander.py`
(`Protocol`, structured reply, temperature 0, 503 and no fallback, no text in logs, ADR-135/137).
Branch: `feat/RAG-6.6-self-query`, from `main` (not from the current 6.5.a branch).

## Contract changes
- boundary: none for clients; `api/openapi.json` unchanged.
- data: none. No migration, no re-ingestion.
- config: `RETRIEVAL_SELF_QUERY` (bool, default false), not in run 0's frozen list; refused with multi-query or HyDE.
- signatures (internal): `FirstStageSearch.rank(..., section: str | None = None)`; `QueryVector` becomes a `NamedTuple` `(text, vector, section=None)`
  so the section travels with the query (the planner is shared between requests and keeps no per-request state); `RetrievalService.__init__` and
  `from_settings` gain `self_query`; `RunSettings` gains `self_query`, left out of the JSON while false.
- sections reach the planner as an injected callable, as `embed` does: `SelfQueryPlanning(extractor, sections: Callable[[], Awaitable[list[str]]],
  embed, ranking, rrf_k)`. `QueryPlanning.queries(question)` is unchanged; `PlanningFactory.create` gains the extractor and `sections`. In ADR-143.

## Requirements (ordered, each independently verifiable)

### R0 — Experiment before code (S)
- files: `docs/features/RAG-6.6/verification.md` only.
- executed how: real `qwen3:8b` with a reply schema whose `section` is one of the folder names or null, on the 5 RAG-3.6 sample questions and 5
  off-topic or general ones (not the golden dataset: nothing is tuned on it): picks, time per call, `ollama ps` (P4), whether the enum is honoured.
  On the dev database: a filtered vector query for the smallest section with and without `SET LOCAL hnsw.iterative_scan = strict_order`
  (row counts, `EXPLAIN ANALYZE`). Capture on `main` the `chunk_id` lists of the 5 samples in all mode/rerank/multi-query/HyDE combinations (AC1).
- gate: the enum is not honoured, a second model copy, or the filtered query under-returns even with iterative scan: stop and report (B4).

### R1 — Filtered first-stage search (M)
- files: `api/app/services/retrievals/strategies.py`, `hybrid_search/vector.py`, `hybrid_search/hybrid.py` (change: `section` filters
  `Document.source_path` by `"<section>/"` with `autoescape`, in both legs; the filtered vector query sets `hnsw.iterative_scan` as R0 showed).
- layer: service.
- test: `api/tests/integration/db/test_db_retrieval_service.py` (change, Docker): only that section's live chunks; a prefix name (`cli` vs `client`)
  does not leak; AC6 with more nearer chunks outside the section than `hnsw.ef_search`; no section gives the old statement.
- executed how: the R0 id lists again, identical (AC1).
- risk: the planner may skip the index in tests; R0's `EXPLAIN` says whether AC6 is really exercised.

### R2 — Setting and `SectionExtractor` (M)
- files: `api/app/config.py` (setting; the planning validator covers all three), `api/.env.example`, `api/.env.development.example`;
  `api/app/services/retrievals/self_query/__init__.py`, `extractor.py` (new: `SectionExtractor.extract(question, sections) -> str | None`,
  `SectionExtracting`, `SectionExtractionUnavailable`, `from_settings`); `api/tests/utils/section_extractor.py` (new fake).
- layer: config, service class.
- test: `api/tests/unit/test_section_extractor.py`: a listed section, null, a name outside the list (unavailable), model down, unparsable reply,
  no question or reply text in logs; `test_config.py`: default off, each refused pair; `test_feature_layout.py` stays green.
- executed how: the real extractor on R0's 10 questions in the `api` container.
- risk: structured-output API checked with Context7 and the installed `langchain-ollama` (D4).

### R3 — Planning, factory, service (M)
- files: `self_query/planning.py` (new `SelfQueryPlanning(FusedPlanning)`: `queries` reads the sections, asks the extractor and returns the question
  with its section, or nothing), `fused_planning.py` (pass the query's section to `rank`), `multi_query/planning.py`, `hyde/planning.py`
  (return `QueryVector`), `planning.py` (factory: third choice; two given raises), `service.py` (parameter; a `_sections()` read of the distinct top
  folders of live documents, in its own short session closed before the model call, database down is 503; `from_settings` mismatch check).
- layer: service.
- test: `test_retrieval_planning.py` (none picked: no query; 503; factory pairs; the HyDE assertion moves to the new shape,
  `[QueryVector("a passage that answers", [0.5])]`, just as strict); db tests AC1 to AC5.
- executed how: R0 id lists with the setting off, identical; on, the 5 samples.

### R4 — Wiring and recording (M)
- files: `api/app/main.py`, `api/app/dependencies.py`, `api/app/schemas/eval/score_history.py`, `api/tests/utils/eval/run_settings.py`,
  `api/tests/eval/conftest.py`.
- layer: provider, schema, test utils.
- test: `test_main_section_extractor.py` (new), `test_retrieval_provider.py`, `test_run_settings.py`, `test_eval_run_settings.py`;
  `test_committed_scores.py` and `test_baseline_file.py` pass on the real files (AC9).
- executed how: rebuilt `api` container, one-off with `RETRIEVAL_SELF_QUERY=true`, `RETRIEVAL_RERANK=false`: `POST /api/v1/search` for the samples
  on and off; one covered and one off-topic chat question; `OLLAMA_LLM` on a dead port gives 503; boot with HyDE also on fails; logs searched for
  question text; time per search. Request and response in `verification.md` (B5).

## Docs to update in this PR
- [ ] docs/features/RAG-6.6/spec.md (criteria checked off), verification.md
- [ ] docs/ARCHITECTURE.md (sub-folder list, a boundary row, flow 5 and 6)
- [ ] docs/DOMAIN_GLOSSARY.md (self-query, section; "Query planning" and "Retrieval strategy" rows)
- [ ] docs/decisions/ADR-143 (soft section filter from the file path, enum reply, no fallback, exclusivity, iterative scan)
- [ ] docs/RUNBOOK.md (switching on, what a 503 means), docs/EVALUATION.md (built, not measured)
- [ ] `.claude/rules/api-project-structure.md` (`self_query/`); an ask-first path, so the human confirms that edit

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| qwen3 picks the wrong section from folder names like `fundamentals` or `recipes` | scores below hybrid, as multi-query did | R0 picks; 6.6.a measures |
| Filtered HNSW search returns too few rows (pgvector 0.8.7, iterative scan off by default) | the filtered ranking is silently thin | R0 counts and `EXPLAIN`; R1 test |
| Changing `rank` and `QueryVector` disturbs the baseline or the other techniques | P2: run 0 no longer comparable | R0 id lists, rechecked after R1 and R3 |
| One more chat-model call per search (seconds) | slower chat, swap (P4) | R0 timing and `ollama ps` |

## Assumptions
- **After R0 (maintainer, 2026-12-19):** the model sees each section with its page file names (read from the database, so `sections` returns
  them), and "no section" is the string `none`, not `null`. No `hnsw.iterative_scan`: the planner searches exactly (`verification.md`).
- The question itself is searched in the section; no separate query text is extracted.
- The sections are read from the database, not written as a constant, so they cannot drift from what is stored.
- A name outside the list is an unusable reply (503), not "no filter": silently dropping it would change what a run measures.
- Estimate: R0 S, R1 M, R2 M, R3 M, R4 M, docs S.
