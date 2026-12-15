# RAG-5.1 — verification

Run on 2026-12-15 on the host, Ollama with `qwen3:8b`, corpus of 193 files (digest `74f4474ddc44...`). Branch `feat/RAG-5.1-golden-dataset-draft`.

## Gates (each run on its own)
| Command | Result |
|---------|--------|
| `uv --directory api run ruff check .` | All checks passed! |
| `uv --directory api run ruff format --check .` | 256 files already formatted |
| `uv --directory api run mypy` | Success: no issues found in 252 source files |
| `uv --directory api run pytest -m "not db and not redis"` | 1112 passed, 367 deselected |
| `uv --directory api run pytest -m "not e2e"` | 1415 passed, 1 error: `test_health_probes.py::test_redis_that_answers_is_up` wants Redis on `localhost:6379`, the stack maps it to 3003; not touched by this change |
| `uv --directory api run python -m app.cli --export-openapi --check` | exit 0 |

## The real run
- `uv --directory api run python -m app.cli --draft-golden-dataset` -> `drafted 40 answerable and 6 not-answerable cases to .../api/eval/golden_dataset.json`, exit 0, 3 min 22 s.
- Ollama unreachable (`OLLAMA_LLM=http://localhost:1`): `the chat model cannot be reached: is Ollama running with the model pulled?`, exit 1, no file (AC7).
- Second run to another path: same 40 files and excerpts, same corpus digest, and all 46 questions word for word equal (AC5). A third run, after the refactor into static methods: same passages and the same 46 questions, but 2 of the 46 expected answers differ by a few words (for example "run" for "process"). So the passages are fixed by the seed and the model's wording is not, as the file's `note` says.
- Two things found by running it, fixed before the final run: at temperature 0 a retry gave the same reply, so a retry now says why the last draft was refused; and the copied-question rule at 6 words in a row refused an honest question with a product name ("version 2 of the MCP TypeScript SDK"), so it is 8 words. This is a new check of this command, not a repo gate.

## Cases (5 of 46 as drafted, not reviewed)
| id | kind | question | expected answer | source |
|----|------|----------|-----------------|--------|
| q001 | how-to | How can a durable run be tested in a NestJS application using the workflows engine? | A durable run is tested by running the workflows engine in a test environment with an in-memory store, using a | `ai/testing.md` |
| q009 | how-to | How can I make my NestJS application portable across different environments? | You can make your NestJS application portable by using Docker. This involves creating a Dockerfile that define | `deployment.md` |
| q017 | how-to | How can you create a new type that includes only specific properties from an existing type in NestJS GraphQL? | You can use the `PickType()` utility function from the `@nestjs/graphql` package to create a new type that inc | `graphql/mapped-types.md` |
| q025 | how-to | How do you subscribe to the response topic in a Kafka-based request-response message pattern using NestJS? | You use the `subscribeToResponseOf()` method provided by `ClientKafkaProxy`, passing the request's topic name  | `microservices/kafka.md` |
| q033 | factual | How does a custom ValidationPipe behave initially in NestJS? | A custom ValidationPipe initially behaves like an identity function, taking an input value and returning it un | `pipes.md` |

Weak drafts exist (for example q003 "How does the service handle updating a product's photo?" does not stand alone). 5.2 reviews all of them; `reviewed` is false.

## Not-answerable questions against `POST /api/v1/search` (top_k 1, 6489 chunks)
`RETRIEVAL_MAX_DISTANCE` is 0.55; no setting was changed.
| id | kind | nearest distance | nearest file | chat would say "not found" |
|----|------|------------------|--------------|----------------------------|
| q041 | out-of-docs | 0.345 | `http/mvc.md` | no |
| q042 | out-of-docs | 0.385 | `tutorials/payments-webhooks.md` | no |
| q043 | out-of-docs | 0.306 | `faq/errors.md` | no |
| q044 | off-topic | 0.503 | `controllers.md` | no |
| q045 | off-topic | 0.668 | `recipes/cqrs.md` | yes |
| q046 | off-topic | 0.480 | `tutorials/background-jobs.md` | no |

Five of six sit under the limit, so the model sees chunks and only the prompt stands between them and a guess. That is the accepted cost already written in ADR-123; this dataset is what 5.3 measures it on.

## Licence
`api/assets/corpus/LICENSE` is "The MIT License", Copyright (c) 2017-present Kamil Mysliwiec. Short one-line excerpts are committed.

## Memory (P4)
No new service or model: `qwen3:8b` as the chat, one request at a time.

## Not verified
- The e2e tests and the Redis health-probe test above.
- The quality of the 46 drafts: that is 5.2.
- Whether the expected answers are right: no automatic check, only the hand review.
