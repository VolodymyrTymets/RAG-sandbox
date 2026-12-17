# RAG-6.2 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr · 2026-12-17

**Signing this plan approves two things beyond the code: the runtime (the Homebrew `llama.cpp` binary on the host) and the model source
(`gpustack/bge-reranker-v2-m3-GGUF`, file `bge-reranker-v2-m3-Q8_0.gguf`, sha256 in R0).**

Pattern followed: `docs/features/RAG-6.1/plan.md` and `api/app/services/chat/retrieval.py` (a retrieval variant behind a setting whose default
is the baseline; `fuse`-style static helpers; `ServiceUnavailableError` on a lost dependency), `api/app/core/llm.py` and `app/core/health.py`
(`httpx` calls to a model server on the host, ADR-108), and `LOCAL_LANGFUSE_HOSTS` in `app/config.py` (a URL setting that must stay local, P1).
No new pattern; the ADR records a technique and a runtime choice. Branch: `feat/RAG-6.2-rerank`.

## Contract changes
- boundary: none for clients. `/search` and `/chat/stream` keep their shapes (`distance` stays cosine); `api/openapi.json` unchanged. New boundary
  "API to reranker": HTTP `POST {RERANK_URL}/rerank` `{"query", "documents": [..]}` to a host `llama-server --reranking`, answered
  `{"results": [{"index", "relevance_score"}]}` (checked in the llama.cpp docs; R0 checks it on the real server).
- data: none, no migration.
- config: `RETRIEVAL_RERANK` (bool, default false), `RETRIEVAL_RERANK_CANDIDATES` (1 to 100, default 20), `RERANK_URL` (default
  `http://localhost:8081`, a local host only), `RERANK_TIMEOUT` (seconds, default 30). None is in run 0's frozen list.
- generated output: none.

## Requirements (ordered, each independently verifiable)

### R0 — Host setup and experiment, before any code (S)
- files: none in the repo except `docs/features/RAG-6.2/verification.md`. Host steps, each shown before it runs: `brew install llama.cpp` (Homebrew's
  stable formula was 1.2.0 on 2026-12-17; the version actually installed is read with `llama-server --version` and recorded in the ADR);
  `curl -L` of `https://huggingface.co/gpustack/bge-reranker-v2-m3-GGUF/resolve/main/bge-reranker-v2-m3-Q8_0.gguf` to
  `~/.cache/rag-sandbox/models/` (outside the repo); the step fails unless the size is 635,676,416 bytes and `shasum -a 256` is
  `a43c7c9b11a4c1517e5bf95151960e1621d1b72f7a493364b01e386cf1aaa1d3` (the hash Hugging Face publishes; BAAI has no GGUF to compare with, so it pins
  integrity, not origin; signing this plan approves this source); start `llama-server -m <file> --reranking --host 127.0.0.1 --port 8081 -c 2048
  --ubatch-size 2048 -np 1`.
- executed how: with the 5 RAG-3.6 sample questions (fixed before any run, so not tuned on the golden dataset): take the vector top 20 from the real
  database (the script of R2 of RAG-6.1, run in the `api` container), `POST /rerank` with those 20 texts, print the order. Also the 20 longest
  corpus chunks in one call (batch size), one call with an empty text, and `ps`/`docker stats` memory of `llama-server`.
- gate: scores identical or random, a 500 on a real chunk that cannot be fixed with the batch size, or more than 3 s for 20 chunks: stop and
  report, no code (B4).
- risk: community GGUF may not rank like the BAAI model; checked only by this experiment and the sha256 in the ADR.

### R1 — Settings and the reranker client (M)
- files: `api/app/config.py` (change: four settings; a validator that `rerank_url` has an http(s) scheme and a host in `{localhost, 127.0.0.1,
  host.docker.internal}`, message never echoing the URL), `api/app/core/rerank.py` (new: `RerankerClient` (with `aclose()`) and `create_reranker(settings)`, which returns the client or `None`, one async `score(query, texts) ->
  list[float]` over `httpx.AsyncClient`, validating one finite score per text and mapping by `index`; two exception classes: `RerankUnavailable`
  (a plain `Exception`: transport error, timeout, any non-2xx status, with the status code and never the text logged) and `RerankError`
  (a `RuntimeError`, not a `ValueError`: a reply that is not JSON or does not hold one finite score per text, a bug). The client catches only
  `httpx.TransportError` and `httpx.HTTPStatusError` itself; `DEPENDENCY_ERRORS` of `health.py` is not reused, because it holds `ValueError`), `api/.env.example`,
  `api/.env.development.example` (change: commented defaults).
- layer: core (a client of a model server, as `llm.py`), config.
- test: `api/tests/unit/test_rerank_client.py` (new; `httpx.MockTransport`, the boundary): scores come back in text order whatever the reply order; a
  wrong count, a duplicate index, an index out of range, a NaN and a non-JSON body each raise `RerankError` (a bug, AC5); a connect error, a timeout,
  a 5xx and a 4xx each raise `RerankUnavailable` (AC4); `RerankError` is not a `RerankUnavailable`; request body holds the question and the texts and nothing else.
  `api/tests/unit/test_config.py` (change: defaults, a remote host and a bad scheme rejected, ranges: AC6).
- executed how: against the host server of R0, `RerankerClient.score` for one question and 5 chunks from a throwaway script in the `api` container.
- risk: `httpx` is not in the runtime dependencies, only in `dev` (it arrives with `ollama`); `health.py` already imports it, so no new dependency,
  but it is flagged for the reviewer (C2).

### R2 — The rerank step in `RetrievalService` (M)
- files: `api/app/services/chat/retrieval.py` (change: optional `reranker`, `rerank_candidates` keyword arguments, defaults off; `search` takes the pool
  from the current mode with `limit = max(k, rerank_candidates)`, rescores it, and returns the top `k`; a static `rerank_order(scores, k)` keeps the
  first-stage order on equal scores), `api/tests/utils/` (change: a hand-written `FakeReranker`).
- layer: service.
- test: `api/tests/unit/test_retrieval_rerank_order.py` (new: order, ties, cut to `k`, empty and one-chunk pools make no call);
  `api/tests/integration/db/test_db_retrieval_service.py` (change, new tests): AC1 off means the reranker is never called and the order is the old one,
  in both modes; AC2 a chunk the fake scores highest comes first although the vector leg ranks it 15th; each chunk keeps its distance; soft-deleted
  chunks never appear; AC3 the fake receives the question and the pool texts only; AC4 a fake that raises `RerankUnavailable` gives
  `ServiceUnavailableError` (the service catches that class only), no question in the log; AC5 a `RerankError` from the fake propagates unchanged.
- executed how: before any change, the 5 sample questions through `search(q, 5)` in the `api` container, the `chunk_id` lists kept; after, the same with
  reranking off (identical, AC1) and on.
- risk: none known beyond the gate (R3).

### R3 — Wiring, the gate and the real run (S)
- files: `api/app/main.py` (change: `app.state.reranker = create_reranker(settings)` beside `embeddings` and `tracer`, built once at startup, opens no connection so the
  app boots with the reranker down; the lifespan closes it with `aclose()` at shutdown), `api/app/dependencies.py` (change: `get_retrieval_service` reads
  `request.app.state.reranker` and passes it with the pool size; it never builds a client per request),
  `api/tests/unit/test_retrieval_provider.py` (change: off gives no reranker, on gives the one on app state), `api/tests/unit/test_main_reranker.py` (new: the app
  builds no client when off, builds one when on, and closes it at shutdown), `api/tests/unit/test_chat_service.py` (change only if a case
  is needed: a reranked list whose first chunk is far but another is near still answers, which the 6.1 gate already does).
- layer: provider.
- test: as above; AC7 on the real stack.
- executed how: host `llama-server` running; `docker compose stop api` (the one-off container publishes the same port 3001), then `docker compose run -d --rm
  --service-ports -e RETRIEVAL_RERANK=true -e RERANK_URL=http://host.docker.internal:8081 --name api-rerank api` (the compose `api` reads only
  `api/.env.development`, which the agent never edits, and the default `http://localhost:8081` does not reach the host from a container), the setting
  printed from inside the container; `docker stop api-rerank` and `docker compose start api` afterwards;
  sign in as the seeded client (token never printed); `POST /api/v1/search` for the 5 samples with reranking on and off, compared; the off-topic chat
  question is "not found in the docs"; one covered chat question is answered; `llama-server` stopped, one search is a 503 `SERVICE_UNAVAILABLE`;
  logs searched for the question and chunk text (D8); memory of `llama-server` and of the container (P4); the time of a search with and without it.
- risk: the gate, see Risks.

### R4 — Docs and ADR (S)
- files: `docs/decisions/ADR-135-local-cross-encoder-reranking.md` (new: host `llama-server`, the model file with repo and sha256, no silent fallback, a
  local-only URL, default off, memory), `docs/ARCHITECTURE.md` (boundary row API to reranker; chat flow 5 and search flow 6, which share the service; the Environments "local" row gets the host
  process on `127.0.0.1:8081`; "External integrations" gets the setup-time model download from huggingface.co beside the github.com fetch), `docs/DOMAIN_GLOSSARY.md` (Reranking,
  Cross-encoder, Candidate pool), `docs/RUNBOOK.md` (install, download with size and sha256, start and stop, check with `curl`; from a container `RERANK_URL` must be
  `http://host.docker.internal:8081`, which a person sets in their own `api/.env.development`; the failure rows),
  `docs/EVALUATION.md` (a line: built, unmeasured, the follow-up must pass the settings into `tests/eval` and `RunSettings`), the spec's criteria.
- test: none. executed how: the RUNBOOK commands are the ones R0 and R3 ran.

## Docs to update in this PR
- [ ] docs/features/RAG-6.2/spec.md (criteria checked off) and `verification.md` (evidence of R0 to R3, tokens `<redacted>`)
- [ ] docs/ARCHITECTURE.md · docs/DOMAIN_GLOSSARY.md · docs/RUNBOOK.md · docs/EVALUATION.md
- [ ] docs/decisions/ADR-135

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| The community GGUF or this `llama-server` version scores wrongly, or rejects long chunks | reranking is noise, or a 503 on real questions | R0 before any code: the 5 samples and the 20 longest chunks, gate in R0 |
| Memory on the 16 GB machine: `qwen3:8b` (about 5 GB) and `bge-m3` are loaded, `llama-server` adds roughly 0.7 GB, the Docker VM is 7.75 GiB (P4) | swapping, slower chat | `ps` and `docker stats` while all three run (R0, R3) |
| The chat gate reads cosine distance, but reranking can move the nearest chunk out of the top `k` | more "not found" answers for covered questions, fewer wrong ones to compare | count refusals of the 5 samples with reranking on and off in R3; ADR-123's "revisit when a reranker" is the follow-up |
| A third-party conversion of the BAAI weights, and a new host binary | supply chain | the exact repo, file, size and sha256 are in this plan and the ADR; a mismatch fails the step; GGUF holds weights only; the server listens on `127.0.0.1` |

## Assumptions
- A2 to A6 of the spec. The script that took the 5 samples through `search` in RAG-6.1 lived in that session's scratchpad, so R0 and R2 write it again (a throwaway, not in the repo). The eval run is a follow-up PR, as for 6.1 (P2): it must pass `retrieval_rerank`, the pool size and the model into the eval
  constructions and `RunSettings`, or a run with the variable set would still measure the baseline.
- `llama-server` binds to `127.0.0.1` (the default); Docker Desktop reaches it at `host.docker.internal` like Ollama, as ADR-108 found.
- Estimate: R0 S, R1 M, R2 M, R3 S, R4 S.
