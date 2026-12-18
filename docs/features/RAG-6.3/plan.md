# RAG-6.3 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr · 2026-12-18

Pattern followed: `docs/features/RAG-6.2/plan.md` and `api/app/services/chat/retrieval.py` (an optional collaborator passed to `RetrievalService`,
off by default, built once at startup in `app/main.py`, wired through `from_settings`; a lost dependency is a `ServiceUnavailableError`, no fallback,
ADR-135), `api/app/services/eval/dataset_drafter.py` (a structured reply from `ChatOllama.with_structured_output` at temperature 0, behind a
`Protocol`), `RetrievalService.fuse` and `_by_id_statement` (RRF and "distance read by id"). No new pattern; the ADR records a technique. The factory is a static method of the service class, not in `core/`.
Branch: `feat/RAG-6.3-multi-query`.

## Contract changes
- boundary: none for clients. `/search` and `/chat/stream` keep their shapes; `api/openapi.json` unchanged.
- data: none, no migration. The one persisted-format change is `scores.json` / `baseline.json`: they must not change (AC7).
- config: `RETRIEVAL_MULTI_QUERY` (bool, default false), `RETRIEVAL_MULTI_QUERY_VARIANTS` (1 to 5, default 3). Neither is in run 0's frozen list.
- signature: `RetrievalService.from_settings(...)` gains an `expander` argument (the app and the eval fixture are its only callers) and raises `RuntimeError` when
  `RETRIEVAL_MULTI_QUERY` and the expander disagree, as it does for the reranker (ADR-136); `RunSettings`
  gets two fields with run 0's values as defaults, left out of the JSON while default (ADR-136).
- generated output: none.

## Requirements (ordered, each independently verifiable)

### R0 — Experiment before any code (S)
- files: `docs/features/RAG-6.3/verification.md` only.
- executed how: with the 5 RAG-3.6 sample questions (not the golden dataset, so nothing is tuned on it), call the real `qwen3:8b` through
  `ChatOllama(temperature=0, reasoning=False).with_structured_output(...)` in the `api` container; record the variants, the time of one call, whether a
  second client with another temperature makes Ollama load a second copy of the model (`ollama ps`, P4), and how often the reply is unusable in 10 calls.
- gate: an unusable reply in more than 2 of 10, or a second copy of the model in memory: stop and report (B4).

### R1 — Settings (S)
- files: `api/app/config.py` (change: two settings, ranges), `api/.env.example`, `api/.env.development.example` (change: commented defaults).
- layer: config.
- test: `api/tests/unit/test_config.py` (change: defaults off and 3, range 1 to 5 rejects 0 and 6; AC7 depends on them).
- executed how: `Settings()` printed from the `api` container with and without the variables.
- risk: none.

### R2 — `QueryExpander` (M)
- files: `api/app/services/chat/query_expander.py` (new: class `QueryExpander(model_for, variants)` with async `expand(question) -> list[str]`, a static
  `clean(question, replies, n)` for AC4, a `Protocol` for the model, `QueryExpansionUnavailable`, raised for an unreachable model, a reply that fails parsing or validation, and an empty cleaned list; prompt text is a
  class constant, the question is never logged; a static `from_settings(settings)` returns it or `None`, built on `create_chat_model(settings,
  temperature=0)` from `core/llm.py`, whose only change is its comment, which now names the query expander as the second caller of `temperature=0`: the dependency points services to core, as `cli/draft_golden_dataset.py` does).
- layer: service (a class, `api-service-classes.md`); nothing in `app/core` imports a service.
- test: `api/tests/unit/test_query_expander.py` (new; a hand-written fake model, the boundary): cleaning drops blanks, copies and duplicates and caps at
  `n`; an unreachable model, a malformed reply (a fake that raises a validation error) and an empty cleaned list each raise `QueryExpansionUnavailable`; the prompt holds the question and nothing else.
- executed how: the real expander on the 5 sample questions in the `api` container; the variants printed and read by a person (not asserted).
- risk: library API shape for structured output: checked with Context7 and the installed `langchain-ollama` source before coding (D4).

### R3 — The multi-query step in `RetrievalService` (M)
- files: `api/app/services/chat/retrieval.py` (change: optional `expander`, `variants`; the mode's ranking moves into one private method `_ranked_rows`
  that both paths use, so the off path is the same code; with an expander, each variant is embedded with `aembed_query` like the question (ADR-137), each query is ranked with the
  mode over the same pool, `fuse` merges the id lists, and the distance of every kept chunk is read against the **original** vector, reusing
  `_by_id_statement`; properties for the recorder), `api/tests/utils/` (change: a `FakeQueryExpander`).
- layer: service.
- test: `api/tests/unit/test_retrieval_multi_query.py` (new: fusion over three rankings, the original counts once, a chunk in two lists beats one in
  one); `api/tests/integration/db/test_db_retrieval_service.py` (change, new tests): AC1 off means the expander is never called and the order is the old
  one in both modes; AC2 a chunk only a variant finds is returned; AC3 every chunk's distance equals its distance to the original question, and the
  smallest of the list still gates the chat; soft-deleted chunks never appear; AC5 a fake that raises gives `ServiceUnavailableError`, no text in the
  log; AC6 the reranker fake receives the original question and the fused pool texts.
- executed how: the 5 sample questions through `search(q, 5)` in `vector` and in `hybrid` before the change (10 id lists kept in `verification.md`), after with it off
  (identical, AC1), then on, in the `api` container. The variant embedding is wrapped in the same `DEPENDENCY_ERRORS` to `ServiceUnavailableError` mapping
  as the question's; one more integration test uses an embeddings fake that raises.
- risk: the shared `_ranked_rows` touches the baseline path: AC1's before/after ids are the guard.

### R4 — Wiring and recording (M)
- files: `api/app/main.py` (change: `app.state.query_expander = QueryExpander.from_settings(settings)` beside `reranker`), `api/app/dependencies.py` (change:
  pass it to `from_settings`), `api/app/schemas/eval/score_history.py` (change: `multi_query`, `multi_query_variants`, default off and 3, refused when
  they do not apply, left out of the JSON while default), `api/tests/utils/eval/run_settings.py` (change: read both from the service; `describe` adds a multi-query part to the header only when on, with a test),
  `api/tests/eval/conftest.py` (change: build the expander for the fixture).
- layer: provider, schema, test utils.
- test: `api/tests/unit/test_retrieval_provider.py` (change: off gives none, on gives the one on app state, and a mismatch of setting and expander raises); the `RunSettings` tests (change: the keys are
  absent while default, present when on, refused when off with a count); `test_committed_scores.py` and `test_baseline_file.py` still pass on the real
  files (AC7).
- executed how: stack up with `RETRIEVAL_MULTI_QUERY=true` set the way R3 of RAG-6.2 did (one-off `api` container, nothing edited in `api/.env.development`);
  `POST /api/v1/search` for the 5 samples with it on and off, compared; the off-topic chat question answers "not found in the docs"; one covered
  question is answered; Ollama stopped, one search is a 503; logs searched for question text (D8); time of a search with and without it; `ollama ps` (P4).
- risk: the eval fixture needs a chat model when on; the retrieval-only eval run itself stays 6.3.a's.

## Docs to update in this PR
- [x] docs/features/RAG-6.3/spec.md (acceptance criteria checked off) and `verification.md`
- [x] docs/ARCHITECTURE.md (flow 5: the step; flow 6: it applies to `/search`, fused order, distances need not rise; boundary "API to Ollama": one more small call per question when on)
- [x] docs/DOMAIN_GLOSSARY.md (Multi-query, Query variant, `QueryExpander`)
- [x] docs/decisions/ADR-137 (technique, one expander at temperature 0, mode per query, fusion across queries, no fallback)
- [x] docs/RUNBOOK.md (how to turn it on and what a 503 from it means); docs/EVALUATION.md: a line that 6.3.a will run it (no scores)

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| The 8B model gives unusable or near-identical variants | the technique shows nothing, or 503s | R0: 10 calls on the sample questions |
| A second Ollama client loads a second model copy or evicts bge-m3 | breaks the 16 GB budget (P4) | R0 and R4: `ollama ps` |
| Moving the baseline path into `_ranked_rows` changes run 0 | P2 broken silently | AC1 before/after ids, and the real-file unit tests |
| Extra latency (one LLM call plus N+1 searches) per chat question | slower chat | R4 timing, reported not gated |

## Assumptions
- The spec's open questions 1 to 4 (current mode per query, equal weights, 503 not fallback, `RunSettings` wiring in this PR).
- Complexity: R0 S, R1 S, R2 M, R3 M, R4 M. Nothing here exceeds a day; if R0 fails, stop (F2).
- Not verified here and left to 6.3.a: whether multi-query beats the previous best.
