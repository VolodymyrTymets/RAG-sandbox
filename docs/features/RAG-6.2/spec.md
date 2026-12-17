# RAG-6.2 — Reranking with a local cross-encoder

## Problem
`RetrievalService.search` ranks chunks by the embedding of the question alone (vector, or vector + keyword since RAG-6.1). An embedding
compares the question and a chunk separately; a cross-encoder reads them together and scores how well the chunk answers the question,
which is the usual fix for a right chunk that sits at rank 6 to 30 (run 0: 8 of 40 questions have no right chunk in the top 5; RAG-3.6
Q5's file is at rank 32 by vector alone). Nothing in the repo can run a cross-encoder, and Ollama has no rerank endpoint (checked: no route,
`POST /api/rerank` is a 404).

## Goal / business value
Goal 1 (learn each technique) and goal 2 (measured search quality: a technique compared with run 0). This ticket builds the technique and
makes it switchable. It does not measure it (see out of scope). All local (P1); memory stated (P4).

## Scope
- in: a host `llama-server --reranking` serving a bge-reranker-v2-m3 GGUF (the maintainer chose this runtime), reached over HTTP like Ollama
  (ADR-108); a small client for it; a rerank step in `RetrievalService` behind `RETRIEVAL_RERANK` (default off) that takes a candidate pool
  from the current mode, rescores it, and returns the best `k`; the model download and install steps in the RUNBOOK; an ADR.
- **out (explicit):**
  - The eval run comparing reranking with run 0 and its row in `EVALUATION.md` / `scores.json`: a follow-up PR (P2, one change per run).
  - Any change to a frozen setting, the golden dataset, the prompt, `RETRIEVAL_TOP_K`, `RETRIEVAL_MAX_DISTANCE` or `RETRIEVAL_MODE`'s default.
  - A new `/search` response field (the rerank score), a `/health` probe for the reranker, Langfuse spans for the rerank step: later tickets.
  - A new Python runtime dependency (the client uses `httpx`, already imported by `app/core/health.py`), a compose service, a second embedding model.
  - Reranker fine-tuning, an LLM-as-reranker, a cloud reranker.

## Acceptance criteria
- [x] AC1 Given `RETRIEVAL_RERANK` unset or false, then `RetrievalService.search` returns exactly what it returns today in `vector` and in `hybrid`
      mode (same `chunk_id` lists for the 5 RAG-3.6 sample questions before and after), and no request goes to the reranker.
- [x] AC2 Given it is on, when the pool holds more than `k` chunks, then the `k` chunks with the highest reranker score are returned, best first;
      equal scores keep their order from the first-stage ranking; each chunk still carries its cosine distance; no soft-deleted chunk appears.
- [x] AC3 Given it is on, then the reranker gets the question and only the text of the pool chunks, the pool is `max(k, RETRIEVAL_RERANK_CANDIDATES)`
      chunks, and a pool of at most one chunk makes no request.
- [x] AC4 Given it is on and the reranker is unreachable, times out or answers with an error status, then the search is a 503 `SERVICE_UNAVAILABLE`
      (a 4xx from the server, such as a pair too long for its batch, is the same 503, and its status is logged) and nothing falls back silently to the first-stage order (a silent fallback would make an eval run measure something else, P2). The question
      and chunk text are never logged (D8).
- [x] AC5 Given a reply that does not hold one finite score per sent chunk (wrong count, duplicate or missing index, NaN), then it is a bug that
      propagates as a 500, not a 503 and not a guess.
- [x] AC6 Given `RERANK_URL` names a host that is not on this machine, then the app refuses to start (P1), as for the Langfuse host.
- [x] AC7 Given an off-topic question with reranking on, then the chat still answers "not found in the docs" (P3): the gate reads the smallest
      cosine distance of the returned chunks.
- [x] AC8 `ruff`, `format`, `mypy`, the unit suite, `pytest` and `--export-openapi --check` pass; `api/openapi.json` is unchanged.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| A chunk longer than the server's batch size | the server rejects the pair: a 503 with the class of the error in the log; R0 sets the batch size from the longest real chunk | AC4 |
| `k` larger than the pool setting | pool is `max(k, RETRIEVAL_RERANK_CANDIDATES)`; `k` results come back | AC3 |
| Fewer chunks than `k` in the corpus | all of them, reranked | AC2 |
| Hybrid mode with reranking | the fused list is cut to the pool, then rescored | A3 |
| The reranker's best chunk is far by cosine distance | the gate may refuse more than without reranking; recorded as a risk, not changed here | A5, ADR-123 revisit |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| A1 | Runtime and who downloads the model? | Answered: host `llama-server`, and I download the weights as the first step of R0 | no |
| A2 | Which model file? | Hugging Face repo `gpustack/bge-reranker-v2-m3-GGUF` (the GPUStack organisation, Apache-2.0, about 100,000 downloads), file `bge-reranker-v2-m3-Q8_0.gguf`, 635,676,416 bytes, sha256 `a43c7c9b11a4c1517e5bf95151960e1621d1b72f7a493364b01e386cf1aaa1d3` (the hash Hugging Face publishes for that file on 2026-12-17). It is a third-party conversion of `BAAI/bge-reranker-v2-m3`: BAAI publishes no GGUF, so there is no upstream hash to compare with, and the sha256 pins what was downloaded, not its origin. The download fails the step if size or hash differ | **yes: signing the plan approves this source** |
| A3 | Order with hybrid? | the first stage (vector or hybrid) gives `max(k, RETRIEVAL_RERANK_CANDIDATES)` chunks; the reranker rescores them | no |
| A4 | Pool size? | `RETRIEVAL_RERANK_CANDIDATES` 20: a few seconds at most on the host, and Q5's file is beyond it by vector alone, so it is a known limit | no |
| A5 | Gate under reranking? | unchanged (smallest cosine distance of the returned list); the effect is measured in the follow-up eval | yes, if refusals rise |
| A6 | Reranker down? | 503, no silent fallback (AC4) | no |
