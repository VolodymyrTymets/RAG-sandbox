# ADR-135 — Reranking with a local cross-encoder: a host llama.cpp server, behind a setting that defaults to the baseline

- **Date:** 2026-12-17
- **Status:** accepted
- **Deciders:** maintainer (runtime: host `llama-server`; the model source named in the signed plan of RAG-6.2; build only, the eval run is a follow-up PR)
- **Ticket:** RAG-6.2

## Context
Run 0 (ADR-133) misses 8 of 40 golden questions. A bi-encoder (bge-m3) embeds the question and a chunk separately; a cross-encoder reads them together and scores how well the chunk answers the question, so it can lift a right chunk from rank 6 to 20 into the top 5. Nothing in the repo could run one: Ollama has no rerank endpoint (no `/api/rerank` or `/v1/rerank` route, a 404 on the installed 0.40.22), and `api/` has no torch, sentence-transformers or onnx (a new runtime dependency needs approval, C2, and a torch image is large on a 7.75 GiB Docker VM, P4).

## Decision
- **Runtime:** a `llama-server --reranking` on the host (Homebrew `llama.cpp` 1.2.0, build 13368, commit `7b923e60a`), reached over HTTP at `http://host.docker.internal:8081` from a container, like Ollama (ADR-108). No Python dependency: the client is `httpx`, which `app/core/health.py` already imports.
- **Model:** `bge-reranker-v2-m3` (BAAI), Q8_0 GGUF from the Hugging Face repo `gpustack/bge-reranker-v2-m3-GGUF`, file `bge-reranker-v2-m3-Q8_0.gguf`, 635,676,416 bytes, sha256 `a43c7c9b11a4c1517e5bf95151960e1621d1b72f7a493364b01e386cf1aaa1d3`. It is a third-party conversion (BAAI publishes no GGUF), so the hash pins what was downloaded, not its origin; the maintainer approved this source by signing the plan. Apache-2.0.
- **Server flags:** `--reranking --host 127.0.0.1 --port 8081 -c 2048 --ubatch-size 2048 -np 1`. The batch size matters: a bidirectional-encoder reranker must fit the whole pair in one micro-batch. The 20 longest corpus chunks (1000 characters) scored without error.
- **Where it sits:** `RetrievalService.search` takes a pool of `max(k, RETRIEVAL_RERANK_CANDIDATES)` chunks from the current mode (`vector` or `hybrid`), the reranker scores each against the question, and the best `k` come back. Each chunk keeps its cosine distance, so the chat gate (ADR-123, ADR-134: the smallest distance of the list) is unchanged. A reranker only reorders the pool: a right chunk outside it, such as the file of RAG-3.6 question 5, cannot be found by it.
- **Switch:** `RETRIEVAL_RERANK` (default off, the baseline of run 0), `RETRIEVAL_RERANK_CANDIDATES` (20), `RERANK_URL`, `RERANK_TIMEOUT` (30 s). None is in run 0's frozen list; the default keeps run 0 valid (P2).
- **No silent fallback:** a reranker that is unreachable, times out or answers non-2xx is a 503 `SERVICE_UNAVAILABLE`. Falling back to the first-stage order would let an eval run measure something other than what its settings say. A 2xx reply without one finite score per sent text is a bug and a 500 (`RerankError` is a `RuntimeError`, not a `ValueError`, because `DEPENDENCY_ERRORS` holds `ValueError`).
- **Local only (P1):** `RERANK_URL` must name `localhost`, `127.0.0.1` or `host.docker.internal`; the app refuses to start otherwise. The question and the chunk text go only to that server, and the log holds the error class or the status code, never the text (D8).
- **Built once:** the client is created at startup in `app/main.py` (`app.state.reranker`, `None` when off) and closed at shutdown, like the embeddings and the tracer; it opens no connection, so the app boots with the reranker down.

What the real server does, which the llama.cpp docs do not say (R0 of RAG-6.2): `relevance_score` is a raw logit, not a probability in [0, 1], and the results come back sorted by score, not in input order. The client places each by its `index` and only the order of the scores is used; there is no score threshold anywhere.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| `sentence-transformers` `CrossEncoder` in the `api` image | a new runtime dependency (C2) with torch: a much larger image and about 1.5 to 2.5 GB more inside the 7.75 GiB Docker VM (P4) |
| A reranker GGUF pulled into Ollama (Qwen3-Reranker) | not a classic cross-encoder, scored by the yes/no answer of a generative model; relies on Ollama exposing the scores, and Ollama has no rerank route |
| ONNX runtime with the model in the image | a new dependency and a model file in the image; no gain over a host server |
| Falling back to the first-stage order when the reranker is down | a measured run would silently measure the baseline (P2) |
| Make reranking the default and re-freeze run 0 | changes the baseline silently; a new baseline is its own PR with its own ADR (ADR-133) |
| A second embedding or an LLM-as-reranker with `qwen3:8b` | one more model call per chunk on the chat model: slow, and the judge would be the answerer (ADR-130) |

## Consequences
- Positive: the technique exists and is switchable with no change to run 0, the API shape, `openapi.json` or the client; no Python dependency.
- Accepted cost: a new host prerequisite (`brew install llama.cpp`, a 636 MB model file) and one more process. Measured on the development machine: `llama-server` about 0.7 GB resident, one search 1.4 to 1.8 s with 20 chunks instead of 0.05 s, and with `qwen3:8b` loaded the host swap was at 6.5 of 7.2 GB, so the 16 GB machine is under pressure with both resident (P4; the baseline stack's swap was not measured).
- Accepted cost: the gate reads cosine distance, which reranking does not improve; a covered question whose nearest chunk is far is still refused, and the reranked top `k` may no longer hold the nearest chunk. The follow-up eval shows whether refusals rise.
- Follow-ups: (1) the eval run with `RETRIEVAL_RERANK=true`: the eval tests build `RetrievalService` themselves without `reranker`, so setting the variable would still measure `vector`; that PR passes the reranker and the pool size in, and adds the setting, the model and the pool size to `RunSettings` and the report header, or `scores.json` cannot tell its run from run 0; (2) a health probe and a Langfuse span for the rerank step; (3) the rerank score in the `/search` response.

## Revisit when
The eval run shows reranking not better than run 0 by more than its spread, the 636 MB model and 0.7 GB do not fit next to the chat model on the machine, or Ollama gains a rerank endpoint (then the host server can go).
