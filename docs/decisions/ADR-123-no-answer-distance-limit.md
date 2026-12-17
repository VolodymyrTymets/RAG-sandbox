# ADR-123 — Answer "not found" without the model when the nearest chunk is too far

- **Date:** 2026-12-10
- **Status:** accepted; refined by ADR-134 (the nearest chunk is the smallest distance of the list, which in `hybrid` mode need not be the first) and ADR-135 (reranking keeps each chunk's cosine distance, so this check is unchanged; whether it refuses more is for the eval)
- **Deciders:** maintainer
- **Ticket:** RAG-4.5

## Context
Task 4.5: an off-topic question gets "not found in the docs", not a guess (P3). Retrieval always returns the `RETRIEVAL_TOP_K` nearest chunks,
however far, so the "no chunk" path of ADR-117 never runs on a filled corpus and only the prompt stood between an unrelated question and
qwen3:8b's memory. It failed: "What is the capital of Australia?" was answered "Canberra", and a poem about the sea was written.

Measured on 2026-12-10 (6489 chunks, bge-m3): the nearest chunk is at 0.26 to 0.50 for 20 questions the docs cover (all but "What is CQRS?"
at most 0.40), at 0.34 to 0.52 for 10 technical questions they do not cover, and at 0.43 to 0.62 for small talk and unrelated questions.
The ranges overlap, so no distance separates covered from uncovered.

## Decision
- **`RETRIEVAL_MAX_DISTANCE`, default 0.55** (cosine distance, 0 to 2). When the nearest chunk is farther, `ChatService.retrieve` returns no
  chunk, and the existing path answers "not found in the docs" with empty sources and no model call. Exactly the limit is answered.
- **Only the nearest chunk is judged.** An answered question gets the same context as before, so the limit changes refusals only.
- **The prompt is unchanged** and stays the guard for questions under the limit.
- **A frozen baseline setting (P2)**, set before run 0 exists (5.6). Change it only as its own eval run.
- `POST /search` keeps returning every chunk with its distance.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| A tighter limit such as 0.45 | refuses covered questions ("What is CQRS?" is at 0.50) |
| Drop each chunk beyond the limit | changes the context of questions that are answered |
| A stricter prompt | the wording is frozen (P2); one change per run |
| A model or cross-encoder that judges relevance | a later technique (6.2, 6.10), measured against this baseline |
| A limit on `/search` | search exists to show what retrieval finds, with distances |

## Consequences
- Positive: clearly unrelated questions are refused the same way every time, in about the time of one search.
- Accepted cost: questions under the limit that the docs do not cover still reach the model. It refused the 10 technical ones tried; it
  sometimes replies to "hello".
- Accepted cost: 0.55 rests on about 40 hand-picked questions. A covered question worded very differently from the docs could be refused.
- Memory (P4): no new service or model.
- Follow-ups: the golden dataset (5.1) includes questions the docs cannot answer; measure the limit there.

## Revisit when
Evaluation (5.x) shows covered questions refused or uncovered ones answered, the embedding model or chunking changes (distances move), or a
reranker (6.2) gives a better relevance score.
