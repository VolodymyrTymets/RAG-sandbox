# RAG-5.3 verification

Branch `feat/RAG-5.3-retrieval-eval-test`. Machine: macOS, Python 3.14.6, Docker, Ollama with `bge-m3` and `qwen3:8b`, corpus folder with 193 files.

## Static checks and tests (each run alone)
| Command | Result |
|---|---|
| `uv --directory api run ruff check .` | All checks passed! |
| `uv --directory api run ruff format --check .` | 266 files already formatted |
| `uv --directory api run mypy` | Success: no issues found in 262 source files |
| `uv --directory api run pytest` | 1542 passed, 18 warnings in 69.65s; the eval test is not collected |
| `uv --directory api run pytest -m "not db and not redis"` | 1173 passed, 367 deselected (run after R2) |

## R2 / AC6: the eval test is collected only on its path
`uv --directory api run pytest --collect-only -q <args>`, count of lines starting `tests/eval/`:

| args | eval tests collected |
|---|---|
| (none) | 0 |
| `-m db` | 0 |
| `-m 'not e2e'` | 0 |
| `-m 'not unit'` | 0 |
| `tests` | 0 |
| `-m 'not db and not redis'` | 0 |
| `tests/eval` | 1 |

## R3 / AC1, AC2, AC4, AC5, AC7, AC9: the real run (first)
`uv --directory api run pytest tests/eval -q` exit 0, 1 passed in 518.73s (8m38s):
```
k=5 · chunk_size=1000 chunk_overlap=200
embedding model bge-m3 at localhost:11434
stored 193 documents, 6489 chunks · corpus digest 74f4474ddc44
scored 40 answerable cases (6 not answerable left out)
recall@5 = 0.8000 (32/40)
MRR@5    = 0.6875
not found in the top 5:
  q005 (factual): What happens when a response does not conform to its expected schema in a NestJS application?
  q017 (how-to): How can you create a new type that includes only specific properties from an existing type in NestJS GraphQL?
  q020 (how-to): How can a client-side application receive real-time updates from a NestJS server using Server-Sent Events?
  q022 (how-to): How does the `@Resource()` decorator define a fixed URI for a resource in a NestJS application?
  q028 (how-to): How can a developer access the underlying driver instance in NestJS when using RabbitMQ?
  q030 (how-to): When should a developer choose to migrate all routes at once during a Fastify to NestJS migration?
  q039 (how-to): How can a guard be applied to a WebSocket gateway in NestJS?
  q040 (how-to): How can a developer apply a pipe to all WebSocket gateways in a NestJS application?
```
The 6489 chunks are the count the runbook and ADR-118 give for these settings. The eight misses are reported, not judged: this is not run 0.

## AC5 failure path: Ollama unreachable
`OLLAMA_EMB=http://localhost:1 uv --directory api run pytest tests/eval -q -x` exit 1 after 0.71s, one error in the fixture, not a skip:
`EmbeddingUnavailableError: cannot get embeddings from Ollama (OLLAMA_EMB, OLLAMA_EMB_MODEL): ConnectionError`.
The message does not print the address (ADR-120), so the proof that the variable reached the test is that the real Ollama on the default port is up (checked: `/api/tags` answered 200 with `bge-m3`) and the run still failed in under a second.

## AC8: the review command, unchanged
`uv --directory api run python -m app.cli --review-golden-dataset` on the committed dataset and the real corpus: exit 0, "46 cases: 40 answerable, 6 not answerable; 0 with a PROBLEM." `test_dataset_reviewer.py` and `test_cli_review_golden_dataset.py` are unchanged and pass.

## AC10: a second run
`uv --directory api run pytest tests/eval -q` again on the same machine and settings: exit 0, 1 passed in 525.58s (8m45s). The lines `stored ... documents, ... chunks`, `scored`, `recall@5`, `MRR@5` and the eight misses are identical to the first run (`diff` of the extracted lines printed no difference): 193 documents, 6489 chunks, recall@5 = 0.8000, MRR@5 = 0.6875.

## After the self-review fixes: a third run, with JUnit
The dataset checks now run before the ingestion, the engine is a fixture, and the property names follow `k`. `uv --directory api run pytest tests/eval -q --junitxml=<file>` exit 0, 1 passed in 522.17ss: same documents, chunks, scores and misses as the first run. The JUnit file holds `recall_at_5` = 0.8, `mrr_at_5` = 0.6875, `scored` = 40, `left_out` = 6 (AC9). Full suite after the fixes: `uv --directory api run pytest` 1543 passed; `ruff check`, `ruff format --check` and `mypy` clean.

## precision@5 added: a fourth run
`uv --directory api run pytest tests/eval -q --junitxml=<file>` on `faa2473`: exit 0, 1 passed in 516.33s (8m36s). recall@5 = 0.8000, MRR@5 = 0.6875 (unchanged), precision@5 = 0.1600 = 32 right chunks / (40 cases x 5): no case had a second right chunk in its top 5. The JUnit file holds `precision_at_5` = 0.16 beside the other properties. The log of runs is `docs/EVALUATION.md`.

## Not verified
- The cloud-tracing half of AC7: `forbid_cloud_tracing` is called in the module fixture but no run had `LANGSMITH_TRACING` set, so AC7 stays unticked.
- Not run in a GitHub Action (the workflow file is out of scope, T4); the Postgres-down case of the eval test was not run for real (Docker was up).
- A `-m` value given as a separate argument that happens to be a path into `tests/eval` would collect the test (it errs towards running it).
