# RAG-6.2.a — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr · 2026-12-17

Pattern followed: `app/schemas/eval/score_history.py` and `tests/utils/eval/score_sheet.py` (RAG-5.4.a, ADR-131: settings that make runs comparable, an additive
schema), `OllamaPreflight` in `tests/utils/eval/preflight.py` (a check that names the host and fails the run), and `get_retrieval_service` in
`app/dependencies.py` (how the app builds the service). No new pattern. PR #32 is merged (`3db0a97`): branch `feat/RAG-6.2.a-eval-wiring` from `main`.

## Contract changes
- persisted format: `eval/scores.json` entries may carry six more keys in `settings`: `retrieval_mode`, `rrf_k`, `candidates`, `rerank`, `rerank_candidates`,
  `rerank_model`. All have defaults (`vector`, none, none, `false`, none, none), `schema_version` stays 1, and `RunSettings` leaves a key out of its JSON form while it holds its default (a wrap `model_serializer`, JSON mode only, so the Python `model_dump` that
  `ScoreRegression._changes` compares keeps every key), which covers both `ScoreHistoryFile.render` and `BaselineFile.render`: every committed entry, `baseline.json` and every
  run-0-like run keep their bytes.
- code: `RetrievalService.from_settings(settings, session_factory, embeddings, reranker)`; read-only properties `rrf_k`, `candidates`, `rerank_candidates`.
- API / OpenAPI / data / config: none.

## Requirements (ordered, each independently verifiable)

### R0 — Ask the real server for its model name (S)
- files: `docs/features/RAG-6.2.a/verification.md` only. Start the host `llama-server` as in the RUNBOOK; read what it returns for `GET /health`, `GET /props`, `GET /v1/models`
  and a one-text `POST /rerank` (the `model` field), saved to files in the scratchpad.
- the raw replies stay in the scratchpad: the reply may hold the full model path with a home folder, and the repo is public, so `verification.md` quotes the file name only (A6).
- gate: if no call gives the model file name, stop and report (AC4/AC5 rest on it). Expected: the `/rerank` reply holds the path, as in R0 of RAG-6.2.

### R1 — `RunSettings` fields and a writer that keeps old bytes (M)
- files: `api/app/schemas/eval/score_history.py` (change: six defaulted fields; a model validator that **rejects** a field which does not apply and is not at its default, such as `candidates`
  in vector mode, like `extra="forbid"` rejects a typo, and also rejects a `rerank_model` that holds `/` or `\` (a path; the repo is public); a wrap `model_serializer` that drops default-valued new keys when `info.mode_is_json()`). The two render functions are not changed.
- layer: schema. The serializer API is checked with Context7 before it is written (D4).
- test: `tests/unit/test_score_history_file.py` and `test_baseline_file.py` (change, new tests): the committed `eval/scores.json` and `eval/baseline.json` each render to their own bytes (AC1); a hybrid
  entry round-trips with its keys; an entry without the keys loads with the defaults; a stray `candidates` in vector mode and a model with a path separator are refused. `tests/unit/test_score_regression.py` (change, new tests): a defaulted
  entry is comparable with run 0, a hybrid or reranked one is not (`_changes` names the field). `test_committed_scores.py` unchanged and passing.
- executed how: `python -c` loads the committed `scores.json` and `baseline.json`, prints the entry count, compares `RunSettings` with `Baseline.settings`, and the byte equality of the render.
- risk: a model validator in a frozen `extra="forbid"` model; covered by the tests above.

### R2 — One place that builds the service (M)
- files: `api/app/services/chat/retrieval.py` (change: `from_settings` classmethod that **raises** when `settings.retrieval_rerank` and `reranker is None` disagree, so a run can never quietly measure without the reranker it records; three read-only properties), `api/app/dependencies.py` (change: `get_retrieval_service` calls it).
- layer: service, provider.
- test: `tests/unit/test_retrieval_provider.py` (change): settings with hybrid, other pool sizes and a reranker arrive as the service's properties, off arrives as `None`; a setting that says on with no client, or off with a client, is refused (AC2, AC6). The eval's `reranker` fixture builds the client with `create_reranker(settings)`.
  The existing `test_http_search.py` and `test_http_chat_stream.py` run unchanged.
- executed how: the 5 RAG-3.6 questions through `POST /api/v1/search` on a rebuilt `api`, reranking off: the chunk ids equal those of `main` (as in R2 of RAG-6.2).
- risk: this touches a production path for a test-wiring ticket (A4); the diff is one call.

### R3 — The eval builds the service from settings and records them (M)
- files: `api/tests/utils/eval/run_settings.py` (new: `RunSettingsBuilder.build(settings, service, k, chunks, digest, ragas_version, rerank_model)` reading mode, pools and reranker from the
  service), `api/tests/utils/eval/preflight.py` (change: `RerankPreflight.check(url)` naming the host and returning the file name, read from `GET /v1/models` `data[0].id` (R0: a bare file name, where the `/rerank` reply and `/props` hold the full path); the pinned name `bge-reranker-v2-m3-Q8_0.gguf` is a constant there, filled in from R0, not a new `Settings` field), `api/tests/eval/conftest.py` (change: a `reranker` fixture that
  creates and closes the client, and a session fixture that runs the preflight when reranking is on, before the ingestion), `api/tests/eval/test_eval_search.py` and `test_eval_answer.py`
  (change: `RetrievalService.from_settings`, `RunSettingsBuilder`, header lines for mode and reranker).
- layer: test code (`tests/utils`, `tests/eval`).
- test: `tests/unit/test_eval_run_settings.py` (new): defaults give run 0's `RunSettings`; hybrid and rerank are read from the service; a stray `RETRIEVAL_CANDIDATES` in vector mode is stored as the
  default, so two vector runs stay comparable (AC2, AC3); a model path is reduced to a file name (AC5). The reranker cases go into the existing `tests/unit/test_eval_preflight.py`
  (`httpx.MockTransport`): server down, wrong model, right model (AC4).
- executed how: `uv --directory api run --group eval pytest tests/eval/test_eval_search.py` twice (about 9 minutes each, Docker and Ollama, one module so nothing is written to `scores.json`):
  (a) defaults: the header lists `retrieval_mode vector, rerank off` and the scores equal run 0 (recall@5 0.8000, MRR@5 0.6875, precision@5 0.1600), proof that nothing drifted;
  (b) `RETRIEVAL_MODE=hybrid RETRIEVAL_RERANK=true` with the host server up: the header shows both and the preflight line; then the server stopped, the run fails before the ingestion naming the host.
  (c) the answer module, defaults: `uv --directory api run --group eval pytest tests/eval/test_eval_answer.py` (one module writes nothing to `scores.json`; about 9 minutes of ingestion plus about 50 of
  answers, with `qwen3:8b` loaded): the header reads `retrieval_mode vector, rerank off` and the run finishes, which shows `test_eval_answer.py` builds its service through `from_settings` (AC2).
  If the machine cannot take it (swap, P4), (c) is listed under "Not verified" in the PR with that reason, not left out.
  The numbers of (b) are a smoke test of the wiring, not the comparison: one module, no `EVAL_NEW_BASELINE`, nothing recorded.
- risk: ordering of session fixtures (the preflight must run before the ingestion); an async fixture of a wider scope runs on another loop, so the client is created per test.

### R4 — Docs, ADR and the full check run (S)
- files: `docs/decisions/ADR-136-eval-wiring-for-techniques.md` (new: one builder for app and eval, settings read from the service, defaults omitted by the writer, preflight, model recorded as a file name),
  `docs/EVALUATION.md` ("Techniques built, not yet measured" becomes "wired, not yet measured"; how to run each technique, with `EVAL_NEW_BASELINE`; the settings that make runs comparable),
  `docs/RUNBOOK.md` ("Scoring retrieval and answers": the env variables, the host server, `RERANK_URL` stays `localhost` for the eval), `docs/ARCHITECTURE.md` (flow 7), the docstring of `ScoreRegression._segments` in `api/app/services/eval/score_regression.py` (lines 60-61 name hybrid search and a reranker as unrecorded changes; they are recorded settings after R1, leave the prompt as the example), `docs/DOMAIN_GLOSSARY.md`
  (only if a term is new), markers in ADR-134 and ADR-135 that their eval follow-up is wired, the spec criteria.
- test: none. executed how: the commands in EVALUATION are the ones R3 ran. Last, each on its own, with the output pasted into `verification.md` (AC7): `ruff check`, `ruff format --check`, `mypy`, `pytest -m "not db and not redis"`,
  `pytest`, `--export-openapi --check`; `git status` shows `.serena/` and `dump.rdb` (not mine) left out of every commit and `git diff --stat origin/main` shows nothing under `api/eval/`.

## Docs to update in this PR
- [ ] docs/features/RAG-6.2.a/spec.md and `verification.md` · docs/EVALUATION.md · docs/RUNBOOK.md · docs/ARCHITECTURE.md · docs/decisions/ADR-136 (+ notes in ADR-134, ADR-135)

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| The new fields change the committed history or `baseline.json` | run 0 and its floor silently differ (P2) | the byte test of R1 on the committed file; `git diff --stat` shows no file under `api/eval/` |
| The recorded settings differ from what ran (a second copy of the settings) | a run labelled vector that measured hybrid, the exact bug of this ticket | RunSettings read from the service object (R2, R3) and the header check in R3 (b) |
| A smoke run's numbers get quoted as the technique's result | a comparison made on one unrecorded run (P2) | the verification says so in one line; nothing is written to `scores.json` or `EVALUATION.md` |

## Assumptions
- A2 to A4 of the spec. The 9-minute retrieval part needs Docker, Ollama with `bge-m3`, the corpus, and for (b) the reranker; RAM is tight (swap was 6.5 of 7.2 GB with the chat model), but the search module does
  not load `qwen3:8b`.
- Estimate: R0 S, R1 M, R2 M, R3 M, R4 S.
