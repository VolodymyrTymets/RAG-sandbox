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
