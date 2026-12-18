# RAG-6.3 — Multi-query

## Problem
`RetrievalService.search` embeds the question once. A question worded unlike its source passage (run 0: 8 of 40 questions have no right
chunk in the top 5, 7 of them how-to questions) lands far from it in embedding space, and one phrasing is all the search tries. The scope
doc has only the title "Multi-query" and no done-when; this spec states it.

## Goal / business value
Goal 1 (learn the technique: the model writes other phrasings of the question, each is searched, the rankings are merged) and goal 2
(measured quality, compared with the previous best in 6.3.a). This ticket builds it and makes it switchable; it does not measure it. All
local (P1): the variants come from the `qwen3:8b` already in Ollama, so no second model (P4).

## Scope
- in: a `QueryExpander` that asks the local chat model for `N` rewordings of the question; a multi-query step in `RetrievalService` behind
  `RETRIEVAL_MULTI_QUERY` (default off) that searches the question and each variant with the current `RETRIEVAL_MODE` and merges the
  rankings by reciprocal rank fusion; the eval records the technique in `RunSettings` so a run cannot be mislabelled (ADR-136's
  follow-up); an ADR; glossary, architecture and runbook lines.
- **out (explicit):**
  - The eval run and its row in `EVALUATION.md` / `scores.json` (6.3.a, a separate PR, P2), and the retrieval-only eval mode, which the
    scope doc says must exist before 6.3.a and does not belong to this ticket.
  - Any change to a frozen setting, the golden dataset, the chat prompt, `RETRIEVAL_TOP_K`, `RETRIEVAL_MAX_DISTANCE` or a default.
  - Making hybrid the default, reranking changes, query rewriting from chat history (6.4), HyDE (6.5), Langfuse spans for the expansion.
  - A new runtime dependency, a compose service, a second model, a cloud model.

## Acceptance criteria
- [x] AC1 Given `RETRIEVAL_MULTI_QUERY` unset or false, then `search` returns exactly what it returns today, in `vector` and `hybrid` mode
      (same `chunk_id` lists for the 5 RAG-3.6 sample questions before and after), and the chat model is not called for variants.
- [x] AC2 Given it is on, then the question is searched with the current mode, each variant is searched with the same mode and the same
      pool, and the rankings are fused by RRF (`RETRIEVAL_RRF_K`, the original question counting as one ranking); the best `k` come back.
- [x] AC3 Given it is on, then each returned chunk carries its cosine distance to the **original** question, including a chunk only a
      variant found; so the "not found in the docs" check reads the same quantity as today (P3). An off-topic question with it on still
      gets "not found in the docs".
- [x] AC4 The variants are cleaned: empty ones, copies of the question and duplicates (case and spacing ignored) are dropped and at most
      `RETRIEVAL_MULTI_QUERY_VARIANTS` (1 to 5, default 3) are used; fewer is fine, none usable is an error (AC5).
- [x] AC5 Given it is on and Ollama cannot be reached, or its reply holds no usable variant, then the search is a 503
      `SERVICE_UNAVAILABLE`, with no silent fallback to the single-query search (a fallback would make an eval run measure something else,
      P2). Neither the question nor a variant is logged (D8).
- [x] AC6 With reranking also on, the rerank step takes the fused pool and scores it against the original question only.
- [x] AC7 `RunSettings` of a run records `multi_query` and its variant count from the service; a run with it off renders `scores.json` and
      `baseline.json` byte for byte as committed.
- [x] AC8 `ruff`, `format`, `mypy`, the unit suite and `pytest` pass; `api/openapi.json` is unchanged. (1907 passed; openapi check exit 0)

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| The model returns the question itself or blanks | dropped (AC4) | assumption |
| The model returns more than `N` | the first `N` after cleaning | assumption |
| Variants are not deterministic | temperature 0 on a separate client; a retrieval-only run is then repeatable for one model build | assumption |
| A chunk found by only one variant | kept, with its distance to the original read by id (as hybrid does) | `_by_id_statement` precedent |
| `/search` and chat both | both follow the setting, as for `RETRIEVAL_MODE` | ADR-134 |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Per-variant search: vector or the current mode? | the current mode, so multi-query composes with hybrid, the previous best | no |
| 2 | Weight of the original question in the fusion? | equal to each variant (plain RRF) | no |
| 3 | Fail or fall back when expansion fails? | fail with 503 (AC5), as ADR-135 decided for the reranker | no |
| 4 | Is the `RunSettings` wiring part of 6.3 or of 6.3.a? | 6.3 (R4): the setting must not exist unrecorded | yes, a glance |
