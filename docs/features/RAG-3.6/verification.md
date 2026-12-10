# RAG-3.6 — verification

Run on 2026-12-10 against the dev stack (`docker compose up -d --build api`), signed in as `client+d1@example.com`.
Database: 193 live documents, 6489 live chunks. Tokens and the password are not recorded here.

## The 5 sample questions (`POST /api/v1/search`, no `top_k`)
Distance is the cosine distance; **bold** is the expected file.

| # | Expected file | Result | Top 5, nearest first (distance, file, heading path) | Chunk ids before and after |
|---|---------------|--------|------------------------------------------------------|----------------------------|
| 1 | `guards.md` | hit | 0.2968 **guards.md** Guards; 0.3620 recipes/passport.md Passport > Built-in Passport Guards; 0.3848 **guards.md** Guards; 0.3980 and 0.4072 **guards.md** Guards > Authorization guard | identical |
| 2 | `exception-filters.md` | hit | 0.3576 microservices/kafka.md Kafka > Custom exception handling; 0.3578 **exception-filters.md** Exception filters; 0.3688 migrating/fastify.md; 0.3701 **exception-filters.md** Exception filters; 0.3705 application/validation.md | identical |
| 3 | `fundamentals/provider-scopes.md` | hit | 0.3999, 0.4295, 0.4338 **provider-scopes.md** (Provider scope, Usage, Scope hierarchy); 0.4392 interceptors.md; 0.4394 fundamentals/dynamic-modules.md | identical |
| 4 | `fundamentals/circular-dependency.md` | hit | 0.2799 **circular-dependency.md**; 0.3361 faq/errors.md; 0.3606 openapi/types-and-parameters.md; 0.3703 and 0.3867 **circular-dependency.md** | identical |
| 5 | `security/rate-limiting.md` | **miss** (accepted) | 0.2926 security/authentication.md Add a sign-in code; 0.3048 tutorials/ai-chat-backend.md Limit each user; 0.3229 websockets/adapter.md Limits; 0.3257 and 0.3259 security/authentication.md Rate-limit sign-in | identical |

Question 5: the first chunk of the expected file is at rank 32 (checked with a large `k` before the change); it is not in
the top 20 either. A case for the Phase 6 techniques; nothing was tuned.

"Before and after": `RetrievalService.search(q, RETRIEVAL_TOP_K)`, which is what the chat passes to the model, was run in
the `api` container on the unchanged code and again after R1; `diff` of the ordered chunk ids was empty (AC9). One chat
question after the change ended with `done` and a grounded answer about guards (smoke test only).

## Other calls
| Call | Result |
|------|--------|
| `top_k: 20` | 200, 20 results |
| off-topic ("bake a sourdough bread") | 200, 5 results, distances 0.5629 to 0.5836 (no threshold until 4.5) |
| no token | 401 `UNAUTHORIZED` |
| question of spaces | 422 `VALIDATION_FAILED`, `question` |
| `top_k: 21` | 422 `VALIDATION_FAILED`, `top_k` |
| one-off `api` container with `OLLAMA_EMB=http://host.docker.internal:1` | 503 `SERVICE_UNAVAILABLE`; log `embedding model is down: ConnectionError` |
| `docker compose stop db`, one search, `docker compose start db` | 503 `SERVICE_UNAVAILABLE`; log `database is down: gaierror` |

- AC7: `docker compose logs api` after the calls had 0 lines with a sample question, the off-topic text or chunk text.
- Time per search: 126 ms for the first, about 43 ms for the next ones.
- Memory (P4): no new service or model; the `api` container used 123 MiB.

## Observed, not part of this ticket
- On 6489 chunks Postgres plans an exact scan, not the HNSW index (`EXPLAIN` of the search query). Results are exact
  today; measure recall if the plan changes (5.3).
- `ingest` restarted once ("cannot reach Kafka") while `api` was being stopped and started for the failure runs, and
  recovered by itself.

- The RUNBOOK example ("How do I create a guard in Nest?", `top_k: 3`) ran with 200; `guards.md` is third, behind
  security/encryption-hashing.md and recipes/passport.md. Another baseline weakness for Phase 6.

## Not verified
- AC6 (empty corpus) was not run on the dev database, which was not cleared; it is covered by
  `test_an_empty_corpus_gives_an_empty_list` and `test_an_empty_corpus_is_a_200_with_no_results`.
