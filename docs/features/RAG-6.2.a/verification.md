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
