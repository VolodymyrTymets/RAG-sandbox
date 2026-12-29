# RAG-7.1 — verification

Run on 2026-12-29 on branch `feat/RAG-7.1-admin-upload`, with the real stack (`docker compose up -d --build api ingest`: db, redis, kafka, migrate, api, ingest), Ollama on the host with `bge-m3` and `qwen3:8b`, the seeded dev admin (`admin+d1@example.com`) and client (`client+d1@example.com`). The scripts were run from the scratchpad; nothing was pasted from memory.

## Static checks and tests (`api/`)
| Command | Result |
|---------|--------|
| `uv --directory api run ruff check .` | All checks passed |
| `uv --directory api run ruff format --check .` | 503 files already formatted |
| `uv --directory api run mypy` | Success: no issues found in 499 source files |
| `uv --directory api run pytest -q -m "not db and not redis"` | 2366 passed, 583 deselected |
| `uv --directory api run pytest -q -m "not e2e"` (Docker for Postgres) | 2883 passed, 65 deselected, **1 error** (below) |

The one error is `tests/integration/db/test_health_probes.py::test_redis_that_answers_is_up`: `redis.exceptions.ConnectionError ... connecting to localhost:6379`. It needs a Redis on that port, which this machine does not expose (the compose Redis was started and the error stayed). The diff touches no Redis code. Not run on `main` to compare.

## Executed against the stack
| AC | What was run | Output |
|----|--------------|--------|
| AC2 | `POST /api/v1/documents` with no token | `401 UNAUTHORIZED` |
| AC1 | the same as the client | `403 FORBIDDEN`; no `File` row (the HTTP test asserts it) |
| AC6 | the admin, file named `bad name.md` | `422`, detail `document_name_not_allowed` |
| AC3 | the admin, `zebrafinch-notes.md` (167 bytes) | `202 {"sourcePath":"uploads/zebrafinch-notes.md","contentHash":"7b0fc280…2c06","size":167}` |
| AC4 | `docker compose logs ingest` after 15 s | `stored uploads/zebrafinch-notes.md: chunks=1` |
| AC4 | `POST /api/v1/search` as the client for "What is the toggle name of the zebrafinch pelican rollout?" | first result `uploads/zebrafinch-notes.md`, text holds `quillbright-7` |
| AC5 | the same name uploaded again with other text (147 bytes) | `202`, ingest `replaced uploads/zebrafinch-notes.md: chunks=1`; `psql`: `uploads/zebrafinch-notes.md | f | live 1 | soft_deleted 1`; the search now returns `quillbright-8` and no `quillbright-7` |
| AC7 | `docker compose stop kafka`, upload `retry-notes.md` | `503 SERVICE_UNAVAILABLE` "The file is stored but could not be queued for ingestion; upload it again" |
| AC7 | Kafka started and healthy, the same upload again | `202`; ingest `stored uploads/retry-notes.md: chunks=1` |

After the self-review fixes (a blank file refused, `live_account` on the route) the stack was rebuilt and these calls were run again: the admin with a white-space file → `422`, detail `document_empty`; the client → `403`; the admin with `after-review.md` → `202`, and ingest logged `stored uploads/after-review.md: chunks=1`. The deleted-admin 401 was not run on the stack: it is `test_a_deleted_admin_is_401_and_nothing_is_stored_or_sent` (real Postgres), and the lock is `test_two_uploads_of_one_name_at_once_wait_for_each_other_and_share_a_row`. After these fixes: ruff check "All checks passed!", ruff format "503 files already formatted", mypy "no issues found in 499 source files", `pytest -m "not db and not redis"` 2366 passed, the six RAG-7.1 test files run with Postgres 82 passed in the files listed above.

AC5's replay half (an old event of a replaced upload does not bring old text back) is a unit test, `test_an_old_event_of_a_replaced_upload_changes_nothing`, not a run on the stack.

## Seen in the run, not a defect of the code
After the 503 the ingest log shows `stored` and then `already stored uploads/retry-notes.md`: the event of the failed request was delivered after Kafka came back (the producer retries), and the retry sent a second one. At-least-once delivery, as ADR-115 says; the consumer skips the repeat. A 503 therefore does not guarantee that no event is sent.

## Not verified
- `test_redis_that_answers_is_up` (above).
- The `e2e` tests (`pytest -m e2e`), which build the production images: not run.
- A file near the 1 MiB limit through the real stack, and the time ingestion takes for it (the largest corpus file is 249,820 bytes).
- The client UI (7.2) and the eval re-run (7.3): out of scope.
- `--build-contextual-chunks` stopping at the first upload: read from the code (`ContextualBuilder._read`), not run.
- The uploads made here stay in the dev database volume (`uploads/zebrafinch-notes.md`, `uploads/retry-notes.md`); the stack was stopped, not removed.
