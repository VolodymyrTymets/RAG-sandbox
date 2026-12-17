# RAG-6.2 — verification

Evidence per requirement, copied from real runs. Tokens and secrets: none were printed.

## R0 — host setup and experiment (2026-12-17)

Host steps (all run on this machine):
- `brew install llama.cpp` → `llama-server --version`: `version: 1.2.0 (build 13368, commit 7b923e60a)`, AppleClang, Darwin arm64.
- Download of `https://huggingface.co/gpustack/bge-reranker-v2-m3-GGUF/resolve/main/bge-reranker-v2-m3-Q8_0.gguf` to `~/.cache/rag-sandbox/models/`:
  `635676416 bytes`, sha256 `a43c7c9b11a4c1517e5bf95151960e1621d1b72f7a493364b01e386cf1aaa1d3`: both equal to the values in the plan.
- `llama-server -m <file> --reranking --host 127.0.0.1 --port 8081 -c 2048 --ubatch-size 2048 -np 1` → `GET /health` `{"status":"ok"}`.

The server's real `/rerank` reply (differs from the llama.cpp docs in two points the client must respect):
- body `{"query", "documents": [..]}` → `{"model", "object":"list", "usage", "results":[{"index", "relevance_score"}]}`, status 200;
- **results are sorted by score, not in input order** (the client maps by `index`);
- **`relevance_score` is a raw logit, not a probability in [0, 1]** (`7.26`, `-11.0`, `-11.04` for one right and two wrong documents). Only the order is used; scores are never compared with a threshold;
- an empty document text is scored (`-4.1`), status 200.

Experiment, a throwaway script run in the `api` container against the real database (vector top 20 of each RAG-3.6 sample question, rescored by the host server reached at `http://host.docker.internal:8081`, so a container does reach a server bound to `127.0.0.1`):

| Question (RAG-3.6) | Expected file | Vector rank | Rerank rank | Time for 20 chunks |
|---|---|---|---|---|
| 1 guard | `guards.md` | 1 | 1 | 1.69 s |
| 2 exception filter | `exception-filters.md` | 2 | 2 | 1.47 s |
| 3 injection scopes | `fundamentals/provider-scopes.md` | 1 | 1 | 1.30 s |
| 4 circular dependency | `fundamentals/circular-dependency.md` | 1 | 1 | 1.26 s |
| 5 rate limiting | `security/rate-limiting.md` | not in top 20 | not in the pool | 1.50 s |

- The 20 longest chunks of the corpus (1000 characters) in one call: status 200, 1.93 s, every score finite. No batch-size error.
- Gate of the plan (scores random, a 500 on a real chunk, or more than 3 s for 20 chunks): none hit. The ordering is meaningful (question 4: the top three are all `circular-dependency.md`); the four samples that were already first or second stay there, so this experiment shows no gain, which is expected for questions the vector search already answers. Whether reranking helps the 8 misses of run 0 is the follow-up eval's question, and a miss whose file is outside the pool of 20 (question 5) cannot be fixed by reranking.
- Memory (P4): `llama-server` resident set 676 MiB. Ollama had only `bge-m3` (0.64 GiB) loaded at the time; `qwen3:8b` loads on a chat request. Host swap was already at 3.7 GB of 5 GB used (`vm.swapusage`) before the chat model was loaded, so the machine has little headroom: the reranker is a cost, not a free addition.

## R1 — settings and the reranker client

- `uv --directory api run ruff check .` → `All checks passed!`
- `uv --directory api run ruff format --check .` → `305 files already formatted`
- `uv --directory api run mypy` → `Success: no issues found in 301 source files`
- `uv --directory api run pytest -m "not db and not redis"` → `1399 passed, 382 deselected` (new: `tests/unit/test_rerank_client.py`, config cases in `test_config.py`)
- Executed: the real `RerankerClient` against the host server (`http://localhost:8081`): `scores: [-11.04, 7.26, -11.01]` for the panda / Paris / guard texts (input order, the right text highest); a closed port gives `RerankUnavailable: the reranker is unreachable`, and the log line holds the error class only (`reranker unreachable: ConnectError`).

## R2 — the rerank step in `RetrievalService`

- `ruff check` → `All checks passed!`; `ruff format --check` → `307 files already formatted`; `mypy` → `Success: no issues found in 303 source files`.
- `uv --directory api run pytest` (everything, real Postgres through testcontainers) → `1799 passed`. New: `tests/unit/test_retrieval_rerank_order.py` (order, ties, cut to k), ten rerank cases at the end of `tests/integration/db/test_db_retrieval_service.py` (AC2 rank-15 chunk first, distances kept, deleted chunk never scored or returned; AC3 pool texts and `max(k, rerank_candidates)`, no call for 0 or 1 chunk; hybrid pool; AC4 `RerankUnavailable` is a `ServiceUnavailableError` with no question in the log; AC5 `RerankError` propagates).
- Executed on the real corpus, in the `api` container (before: the container's baseline code; after: the three changed files copied in; the 5 RAG-3.6 questions, k = 5, `RETRIEVAL_MODE=vector`):
  - **AC1:** reranking off → the `chunk_id` lists of all 5 questions are identical to the baseline code's (`identical off==before: True` ×5).
  - Reranking on (host server, pool 20) → the lists change for all 5; this run does not judge whether that is better. Q1 and Q4 keep their file first; Q2 puts `application/validation.md` above `exception-filters.md` (the vector search had `kafka.md` first and the file second); Q3 keeps `provider-scopes.md` first; Q5 stays a miss (its file is not in the pool of 20). Five hand-picked questions say nothing about quality: that is the follow-up eval's job.

## R3 — wiring, the gate and the real run

Static checks and tests after the last code change of R3 are in "Final run" below.

Executed on the real stack: `docker compose stop api`, then `docker compose run --build -d --rm --service-ports -e RETRIEVAL_RERANK=true -e RERANK_URL=http://host.docker.internal:8081 --name api-rerank api` (the image built from this branch); printed from inside the container: `True 20 http://host.docker.internal:8081 vector`. Signed in as the seeded client (token held in a script variable, never printed). Reranker: the host `llama-server` of R0.

| Call | Result |
|---|---|
| `POST /api/v1/search` ×5 (the RAG-3.6 questions), reranking on | 200 each, 1.36 to 1.77 s; order as the R0 experiment; each chunk still has its cosine distance (e.g. Q4 `circular-dependency.md` 0.28 first) |
| the same ×5, reranking off (normal `api`) | 200 each, 0.05 to 0.13 s; baseline order (Q2 `kafka.md` first, `exception-filters.md` second) |
| `POST /api/v1/chat/stream`, off-topic ("What is the best recipe for a chocolate cake?"), reranking on | events `token` ×1, `sources` (`{"sources":[]}`), `done`: "not found in the docs", the model is not called (AC7, P3) |
| `POST /api/v1/chat/stream`, covered Q1, reranking on | 200, 20.4 s, `token` ×151, `sources` with `guards.md` first, then `recipes/passport.md`; `done` |
| `llama-server` stopped, `POST /api/v1/search` | **503** `{"error":{"code":"SERVICE_UNAVAILABLE",...}}`, twice (AC4); no fallback to the vector order |

- D8: `docker logs api-rerank` (32 lines) holds 0 matches for the off-topic question, the covered question or a chunk sentence; the failure line is `reranker unreachable: ConnectError` and nothing else of the call.
- P4, memory, measured with the chat model loaded: `llama-server` resident 676 MiB when idle in R0, 317 MiB after the OS paged it out during the chat; `api-rerank` container 157.6 MiB of the 7.75 GiB Docker VM; Ollama had `qwen3:8b` (5.2 GiB) loaded and `bge-m3` unloaded; **host swap 6.5 GB of 7.2 GB used**, 0.6 GB free. The 16 GB machine is under memory pressure with the chat model and the reranker both resident; reranking adds about 0.7 GB and 1.4 to 1.8 s per search. Whether the baseline stack alone showed the same swap was not measured.
- Afterwards: `docker stop api-rerank`, the normal `api` recreated from the same image (`sha256:fcf25513aaf8` both), `rerank False | mode vector` printed from it; `api-rerank` removed (`--rm`); the host `llama-server` stopped.

## Final run (after the last code change, commit `0d174fd`; docs only after it)

Each command run on its own from the repo root:
- `uv --directory api run ruff check .` → `All checks passed!`
- `uv --directory api run ruff format --check .` → `308 files already formatted`
- `uv --directory api run mypy` → `Success: no issues found in 304 source files`
- `uv --directory api run pytest` → `1805 passed, 19 warnings in 94.52s` (everything, including the database tests)
- `uv --directory api run python -m app.cli --export-openapi --check` → exit 0; `api/openapi.json` not in the diff (AC8)

Added lines contain no `noqa`, `type: ignore`, skip or xfail. No existing test was weakened: the only change to an existing test helper is `request_with_state` in `test_retrieval_provider.py`, which now sets `reranker=None` on the fake app state because the provider reads it.

## Not verified
- Whether reranking improves the search: no eval run was made (a follow-up PR, P2). The five RAG-3.6 questions are a smoke test, not a measurement.
- The eval tests with reranking on: they build `RetrievalService` without a reranker, so they cannot use it yet (ADR-135 follow-up).
- Memory without the reranker under the same chat load (the swap figure has no baseline).
- The `RUNBOOK` install commands on a machine without llama.cpp: they are the commands R0 ran, but a fresh install was not repeated.
- The client (`client/`) was not touched or run.

## After the self-review (`code-reviewer`: 0 blocking, 2 should-fix, 4 nits)

Fixed: the hybrid rerank test now has a keyword-only chunk and asserts the exact fused pool and the final order; the provider test asserts that the service holds the very reranker of the app state (`RetrievalService.reranker` replaces the `reranks` bool); `test_main_reranker.py` closes the clients it builds; AC8 ticked; the RUNBOOK no longer states a 4xx for an over-long pair (not observed). Left as is, flagged in the PR: `httpx` is imported at runtime but declared only in the `dev` group (`health.py` and `dataset_drafter.py` already do the same).

Re-run after that change, each on its own: `ruff check` → `All checks passed!`; `ruff format --check` → `308 files already formatted`; `mypy` → `Success: no issues found in 304 source files`; `pytest` → `1805 passed`. Executed again on a rebuilt image with reranking on: `POST /api/v1/search` ×5 → 200, 1.3 to 3.0 s (the first call slower), same order as before; then the stack restored (`rerank False | mode vector`), the one-off container and the host `llama-server` stopped.
