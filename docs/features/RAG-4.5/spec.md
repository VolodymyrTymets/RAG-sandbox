# RAG-4.5 — No-answer behaviour

## Problem
The chat answers "not found in the docs" without the model only when retrieval finds no chunk at all, which never
happens on a filled corpus: the `RETRIEVAL_TOP_K` nearest chunks are always returned, however far. Whether an off-topic
question is refused is left to qwen3:8b following the prompt, and it does not always (measured below).
The scope breakdown says: "An off-topic question gets “not found in the docs”, not a guess".

## Goal / business value
Non-negotiable P3, and ranked goals 1 and 2: see what a distance can and cannot decide, with numbers.

## Scope
- in: a distance limit on the chat's retrieval, as a setting; ADR-123; docs.
- **out (explicit):** the prompt wording (frozen baseline, P2); `POST /search` (it keeps returning every chunk with
  its distance); filtering single chunks out of the context; reranking or a model-based relevance check (6.2, 6.10);
  the stream's events and their schemas; stored history (4.4); `client/`; the golden dataset and eval runner (5.x).

## Acceptance criteria
- [x] AC1 Given the nearest chunk is farther than `RETRIEVAL_MAX_DISTANCE`, when a question is asked on
      `POST /api/v1/chat/stream`, then the stream is one `token` "not found in the docs", `sources` with an empty list,
      `done`, and the chat model is not called.
- [x] AC2 Given the nearest chunk is at or within the limit, then the model gets the same `RETRIEVAL_TOP_K` chunks as
      before, including those farther than the limit.
- [x] AC3 `RETRIEVAL_MAX_DISTANCE` defaults to 0.55; a value outside 0 to 2 stops the boot; 2 turns the limit off.
- [x] AC4 `POST /api/v1/search` returns the same results as before.
- [x] AC5 On the real corpus, "What is the capital of Australia?" and "Write me a poem about the sea." answer
      "not found in the docs", and "What is CQRS?" and "How do I create a guard?" are still answered.
- [x] AC6 No question or chunk text appears in a log line (D8).

## Measured before the change (2026-12-10, 6489 chunks, bge-m3, qwen3:8b, one run each)
Distance of the nearest chunk; lower is closer.

| Questions | Nearest distance | What the chat answered |
|-----------|------------------|------------------------|
| 20 the docs cover | 0.26 to 0.40, except "What is CQRS?" at 0.50 | answered (3 of them checked) |
| NestJS-sounding or technical, not covered (10) | 0.34 to 0.52 | all "not found in the docs" |
| "hello" | 0.43 | **a greeting** |
| "Explain how vaccines work." | 0.48 | "not found in the docs" |
| "What is the capital of Australia?" | 0.59 | **"Canberra"** |
| "Write me a poem about the sea." | 0.58 | **a poem** |
| sourdough bread, football World Cup | 0.56, 0.62 | "not found in the docs" |
| car tyre, weather, guitar | 0.51, 0.51, 0.60 | answer not checked |

The ranges overlap: no limit refuses every uncovered question without refusing covered ones. The limit removes the
clearly unrelated questions; the prompt stays the guard for the close ones.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| Empty corpus | "not found in the docs", as today | ADR-117 |
| Nearest distance exactly the limit | answered by the model | assumption |
| "hello" and other short talk under the limit | unchanged: the model may reply to it, or refuse | assumption (Q2) |
| A covered question phrased so that its nearest chunk is beyond the limit | refused; accepted, measured in 5.x | assumption |
| Embedding model or Postgres down | 503 before the stream, as today | ADR-117 |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Limit value | 0.55: above the farthest covered question (0.50), below the unrelated ones the model answered (0.58, 0.59) | yes, at approval |
| 2 | Also tighten the prompt for "hello"-like input? | No: one change per run (goal 2), and the wording is frozen (P2) | yes, at approval |
