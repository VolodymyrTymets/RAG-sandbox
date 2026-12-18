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

## R4 — wiring and recording (2026-12-18)
Executed on the dev stack: `docker compose stop api`, then one-off containers of the image built from this branch
(`docker compose run -d --rm --service-ports -e RETRIEVAL_RERANK=false -e RETRIEVAL_MULTI_QUERY=<false|true> --name api-mq api`), the settings printed from
inside each (`mode vector rerank False multi_query True 3`); signed in as the seeded client with the public development password (token held in a variable, never
printed); `POST /api/v1/search` for the 5 RAG-3.6 questions, the off-topic question, and `POST /api/v1/chat/stream`. Afterwards `docker compose up -d api`.

| Check | Off | On |
|-------|-----|----|
| `/search` Q1 guard (top 3) | guards 0.297, passport 0.362, guards 0.385 (the RAG-3.6 numbers) | passport 0.362, multi-tenant-saas 0.433, guards 0.407 |
| `/search` Q5 rate limiting (top 3) | authentication 0.293, ai-chat-backend 0.305, adapter 0.323 | authentication 0.326, ai-chat-backend 0.305, rest-api-jwt-authentication 0.350 |
| time of one `/search` | 0.0 to 0.1 s | 3.0 to 4.4 s (one chat-model call, then 4 searches) |
| off-topic `/search`, smallest distance | 0.565 | 0.565 (AC3: the same quantity) |
| off-topic chat | `sources` with `[]`, 1 `token`, `done` ("not found in the docs") | the same (P3) |
| covered chat Q1 | 200, 147 `token`, sources guards.md first | 200, 93 `token`, sources passport.md first |
| chat model unreachable (`OLLAMA_LLM` on a dead port), multi-query on | | `/search` 503 `SERVICE_UNAVAILABLE`, no fallback (AC5); log line `query expansion: the chat model is down: ConnectError` |
| log lines holding a sample question or chunk text | 0 | 0 (both the working and the failing run, D8) |
| memory (P4) | | `api-mq` 137.8 MiB; `ollama ps`: one `qwen3:8b` (5.6 GB) and `bge-m3` (0.7 GB), no second copy |

Unit suite 1505 passed; `ruff`, `ruff format --check`, `mypy` clean; `--export-openapi --check` exit 0 (`openapi.json` unchanged); `test_committed_scores.py` and
`test_baseline_file.py` pass on the real `scores.json` and `baseline.json` (AC7: the new keys are left out while default).

Two findings, neither a defect of this ticket:
- The development stack's own `api/.env.development` has `RETRIEVAL_RERANK=true`, and the host `llama-server` is not running, so the normal `api` container answers 503 on every
  search and chat today (log: `reranker unreachable: ConnectError`). Seen before any multi-query setting was on; the one-off containers above turn it off.
- With multi-query on, the nearest chunk of the question can fall out of the fused top 5 (Q1: guards 0.297 is no longer first). The chat's "not found" check reads the smallest
  distance of the returned chunks, so a covered question whose only near chunks drop out could be refused. Not seen here (Q1 answered); 6.3.a should count refused answers.

## Self-review (`/review-pr`, 2026-12-18)
`code-reviewer` on `git diff main...HEAD`: 1 blocking, 3 should-fix, 4 nits. All acted on:
- **Blocking, fixed:** `with_structured_output` parses the reply inside `ainvoke` and raises `OutputParserException` (a `ValueError` whose message quotes the model's raw text), which the expander did not catch: a malformed reply would have been a 500 that logged the wordings (D5, D8), not the 503 of AC5. Checked on the installed `langchain-core` parser. The expander now catches it, logs the class only and raises `QueryExpansionUnavailable` unchained (`from None`, as for a Pydantic `ValidationError`, whose message also quotes the input). New unit test with a fake that raises the real exception class.
- **Test strength, fixed:** the hybrid-variant test no longer depends on random chunk ids (the chunk points away from the question, so only the variant's keyword leg can put it in the top 3; with the leg reading the question's text instead, the test fails: checked by mutation, then restored); the reranker test uses a pool of 2 and asserts the fused pool is exactly `{chunk 0, chunk 5}`.
- **Docs, fixed:** the plan said one `aembed_documents` call; the code and ADR-137 embed each variant with `aembed_query`. Plan corrected, its docs checklist ticked, a no-timeout note added to ADR-137. Boolean assertions and a stale docstring tidied.

### Executed after the review fixes (final code)
- Real `QueryExpander.from_settings` with `RETRIEVAL_MULTI_QUERY=true` on the 5 RAG-3.6 questions against the local `qwen3:8b`: 3 on-topic wordings each (all name NestJS, none a copy of the question).
- The real `PydanticOutputParser` of `with_structured_output`, fed `{"queries": "a wording the parser quotes back"}`, through `QueryExpander.expand`: raised `QueryExpansionUnavailable` with `__cause__` `None`; the only log line was `query expansion: the reply is not usable: OutputParserException`; the quoted wording appears in no log line.
