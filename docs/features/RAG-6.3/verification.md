# RAG-6.3 — verification

## R0 — experiment before code (2026-12-18)
Host: Ollama with `qwen3:8b`, `ChatOllama(temperature=0, reasoning=False).with_structured_output(<pydantic: queries: list[str]>)`, the 5 RAG-3.6 sample
questions (not the golden dataset), run from `api/` with a scratch script outside the repo.

| Check | Result |
|-------|--------|
| unusable replies (not parsed, or no non-blank query) in 10 calls | 0 of 10 |
| time of one call | 2.4 to 7.3 s (the first call includes loading the model), mostly about 3 s |
| copies of the model in memory after a temperature-0 client and a default-temperature client | one: `ollama ps` shows a single `qwen3:8b`, 5.6 GB, 100% GPU (P4: no added memory) |
| variants with a neutral prompt | drift off the corpus: "exception filter ... in C#", "injection scopes ... a healthcare provider", "medical provider" |
| variants with a prompt that says the question is about the NestJS docs | all 15 stay on topic, each worded differently from the question |

Finding for R2: the prompt names the NestJS documentation (a class constant of `QueryExpander`); the neutral prompt would add off-corpus queries.
The gate (more than 2 unusable in 10, or a second model copy) did not trip.

## R3 — the multi-query step (2026-12-18)
The 5 RAG-3.6 sample questions through `RetrievalService(...).search(q, 5)` in the `api` container, in `vector` and in `hybrid` mode: 10 lists of chunk ids.
"Before" was taken in the running container, built from `main` (no `query_expander.py` in it); then `docker compose up -d --build api` from this branch.

| Run | Result |
|-----|--------|
| before (main) vs after, multi-query off, both modes | the 10 id lists are byte-identical (`cmp` of the two JSON files): AC1 |
| after, multi-query on (real `qwen3:8b`, 3 variants, temperature 0) | every list changes: vector 1 to 3 of 5 chunks kept, hybrid 2 to 4 of 5 kept; this says the step acts, not that it helps (6.3.a measures that) |

Tests: `tests/integration/db/test_db_retrieval_service.py` and `tests/unit/test_retrieval_multi_query.py` 43 passed (real Postgres in a testcontainer); unit suite 1490 passed.
Test-writing note: with k = 4 the tied filler chunks of the two rankings fused above a real variant hit; the test uses k = 2, where the pool holds only the chunks each query ranks first.
