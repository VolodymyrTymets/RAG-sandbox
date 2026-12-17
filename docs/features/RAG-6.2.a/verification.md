# RAG-6.2.a — verification

Evidence per requirement, copied from real runs. The raw server replies stay in the scratchpad: some of them hold the full model path with a home folder, and the repo is public.

## R0 — what the real server reports as its model (2026-12-17)

Host `llama-server` 1.2.0 started as in the RUNBOOK (`--reranking --host 127.0.0.1 --port 8081 -c 2048 --ubatch-size 2048 -np 1`); four calls, all status 200:

| Call | Where the model name is | Value (file name only) |
|---|---|---|
| `GET /health` | not there | `{"status":"ok"}` |
| `GET /v1/models` | `data[0].id` | `bge-reranker-v2-m3-Q8_0.gguf` (a bare file name) |
| `POST /rerank` | `model` | the full path of the file, ending in `bge-reranker-v2-m3-Q8_0.gguf` |
| `GET /props` | `model_path` is the file name; `model_alias` is the full path | `bge-reranker-v2-m3-Q8_0.gguf` |

Decision: the preflight reads `GET /v1/models` `data[0].id`: a cheap GET, no scoring, and no path to leak. `RunSettingsBuilder` still reduces whatever it is given to a file name (AC5). Gate of the plan (no call gives the model name): not hit.

## R1 — `RunSettings` fields and files that keep their bytes

Pydantic 2.14.2; the wrap `model_serializer` with `info.mode` (`'python'` or `'json'`) was read in the Pydantic docs through Context7 before it was written.
- `uv --directory api run ruff check .` → `All checks passed!`; `ruff format --check .` → `309 files already formatted`; `mypy` → `Success: no issues found in 305 source files`.
- `uv --directory api run pytest -m "not db and not redis"` → `1436 passed, 393 deselected`. New: `tests/unit/test_run_settings.py`; the committed `scores.json` and `baseline.json` each render to their own bytes (`test_score_history_file.py`, `test_baseline_file.py`); a hybrid or reranked entry is not comparable with run 0 and a run with run 0's values is (`test_score_regression.py`). `test_committed_scores.py` and `test_baseline_frozen.py` unchanged and passing.
- Executed on the real files: 6 entries and run 0 load; the last three entries have run 0's settings; `scores.json` and `baseline.json` render byte-identical; no technique key in `scores.json`; `git diff -- api/eval` is empty (0 lines).

## R2 — one place that builds the service

- `ruff check` → `All checks passed!`; `ruff format --check` → `309 files already formatted`; `mypy` → `Success: no issues found in 305 source files`; `pytest` (everything, real Postgres) → `1833 passed`.
- New in `tests/unit/test_retrieval_provider.py`: every retrieval setting (mode, `rrf_k`, `candidates`, `rerank_candidates`) arrives in the service; `from_settings` hands the given client on; a client with `RETRIEVAL_RERANK` off, and the setting on with no client, are each refused (`RuntimeError`). `test_http_search.py` and `test_http_chat_stream.py` pass unchanged (AC6).
- Executed: image rebuilt from this branch, a one-off container with `RETRIEVAL_RERANK=false` (printed from inside: `rerank False | mode vector`), the 5 RAG-3.6 questions through `POST /api/v1/search`: the (file, distance) lists are identical to those the baseline code gave before RAG-6.2 for 5 of 5 questions.
- Found on the way, not changed: the normal `api` container now reads `RETRIEVAL_RERANK=true` and `RERANK_URL=http://localhost:8081` from the maintainer's own `api/.env.development` (it said `False` after RAG-6.2's R3). From a container `localhost` is the container itself, so every search is a 503 there until the URL is `http://host.docker.internal:8081` and the host server is up, or the setting is off again. The file was not read or edited.

## R3 — the eval builds the service from settings and records them

- `ruff check` All checks passed; `ruff format --check` 311 files already formatted; `mypy` no issues in 307 files; `tests/eval` still collects (9 tests).
- (a) `RETRIEVAL_MODE=vector RETRIEVAL_RERANK=false pytest tests/eval/test_eval_search.py` → passed in 8m18s; header `retrieval vector · no reranker`; recall@5 0.8000 (32/40), MRR@5 0.6875, precision@5 0.1600 = run 0; nothing written to `scores.json`; `git status api/eval` empty.
- (b) `RETRIEVAL_MODE=hybrid RETRIEVAL_RERANK=true`, host server up → passed in 9m19s; preflight line at +0.5 s (before ingestion): `reranker: bge-reranker-v2-m3-Q8_0.gguf at localhost:8081, pool of 20`; header `retrieval hybrid · rrf_k=60 candidates=20 · reranked by bge-reranker-v2-m3-Q8_0.gguf over a pool of 20`. The run passed; its scores are not quoted here: it combined two techniques in one unrecorded run, which is not a comparison (P2), and nothing was written.
- (b2) `RETRIEVAL_RERANK=true`, server stopped → exit 1 at setup at +0.7 s, before any ingestion: `the reranker at localhost:8081 is not answering (ConnectError): start llama-server ...` (AC4).
- (c) `RETRIEVAL_MODE=vector RETRIEVAL_RERANK=false pytest tests/eval/test_eval_answer.py` → passed in 59m21s; header `retrieval vector · no reranker`; 37 judged, 3 refused; faithfulness 0.9468, answer relevancy 0.9820, context precision 0.8636 (within run 0's spread); nothing written to `scores.json` (one module), `git status api/eval` empty. `test_eval_answer.py` builds its service through `from_settings` (AC2).

## R4 — docs, ADR and the full check run

ADR-136 written; `EVALUATION.md`, `RUNBOOK.md`, `ARCHITECTURE.md`, ADR-134 and ADR-135 updated; the stale docstring of `ScoreRegression._segments` fixed. Each check on its own, after the last code change:
- `uv --directory api run ruff check .` → `All checks passed!`
- `uv --directory api run ruff format --check .` → `311 files already formatted`
- `uv --directory api run mypy` → `Success: no issues found in 307 source files`
- `uv --directory api run pytest` → `1852 passed, 19 warnings in 104.11s` (after the self-review fixes)
- `uv --directory api run python -m app.cli --export-openapi --check` → exit 0; `api/openapi.json` not in the diff; nothing under `api/eval/` in the diff (AC1, AC7).

## Not verified
- No technique was measured: run (b) was a wiring smoke test of two techniques at once, its scores deliberately not recorded.
- The answer module with hybrid or reranking on was not run (the wiring is shared with the search module, which was).
- Memory with `qwen3:8b`, the reranker and the eval together was not measured.

## Self-review (`code-reviewer`: 0 blocking, 3 should-fix, 4 nits), all fixed
- `test_baseline_frozen.py`: `FROZEN` now also ties `retrieval_mode` and `rerank` to the `Settings` defaults, so changing `RETRIEVAL_MODE` or `RETRIEVAL_RERANK` defaults fails a unit test (P2). This strengthens a frozen-settings test; nothing was loosened.
- The smoke-run scores of two techniques at once are no longer quoted anywhere.
- The `cast(Any, object())` stand-ins were replaced by `async_sessionmaker()` and the existing `FakeEmbeddings`; `build()` returns `RunSettings`.
- Serializer: a key already dropped by `exclude_none` no longer raises `KeyError` (regression test added); header test uses distinct values; the preflight docstring says it confirms the file, not the `--reranking` flag.
- Re-run, each on its own: `ruff check` All checks passed; `ruff format --check` 311 files already formatted; `mypy` no issues in 307 files; `pytest` 1852 passed; `--export-openapi --check` exit 0.
