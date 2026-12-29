# RAG-7.4 — verification

Run on 2026-12-29, branch `feat/RAG-7.4-kafka-e2e`, Python 3.14.6, Docker 29.6.2, the development stack running beside the tests (the tests never touch it).

## R1: the broker
The compose image starts with an advertised address that is written after the start (the mapped port is known only then), so the fallback to `confluentinc/cp-kafka` was not needed and nothing new was pulled.
```
$ uv --directory api run python <scratch script: new_kafka().start(), publish, poll>
started in 2.5 localhost:54675
GOT ConsumedEvent(topic='t.x', partition=0, offset=0, key=b'a.md', value=b'{"source_path":"a.md","content_hash":"000…0"}')
$ uv --directory api run pytest tests/unit/test_kafka_image.py   -> 1 passed
$ uv --directory api run pytest "tests/e2e/test_ingestion_real_kafka.py::test_a_document_added_event_makes_the_round_trip_through_a_real_broker"   -> 1 passed in 3.92s
```

## R2, R3: the flows
`pytest tests/e2e/test_ingestion_real_kafka.py` → 6 passed (round trip; corpus events stored with 1024-dimension embeddings; a committed offset is not read again by its group; an invalid event is skipped and the next one stored; an admin upload stored; a re-upload replaces the chunks and the old event is skipped on its hash).

Stability, 10 runs in a row: `6 passed in 5.02s, 4.88s, 4.91s, 4.83s, 4.78s, 4.97s, 5.20s, 4.96s, 5.28s, 4.91s`. Slowest 5.28 s.

## Failing, then passing (B5)
The assertion of AC3 is not vacuous. With the "same group" consumer pointed at a new group (temporary edit, undone with `git checkout`):
```
E  AssertionError: assert (b'guides/sta...3c96a4.md', 0) == (b'third.md', 2)
1 failed
```
and with the edit undone: `1 passed`.

## AC7: Docker down, broker that does not start
```
$ DOCKER_HOST=unix:///nonexistent pytest tests/e2e/test_ingestion_real_kafka.py -k round_trip
no Kafka for the e2e tests: the broker did not start (DockerException: Error while fetching server API version: ...); start Docker (see docs/RUNBOOK.md)
1 error
$ START_TIMEOUT_SECONDS = 1 (temporary edit, undone)
no Kafka for the e2e tests: the broker did not start (TimeoutError: Container did not emit logs containing '.*Kafka Server started.*' within 1.000 seconds. ...
```
A broker that exits while starting (self-review finding: `KAFKA_PROCESS_ROLES` set to `bogus`, temporary edit, undone) gave `no Kafka for the e2e tests: the broker did not start (RuntimeError: Container exited (status: exited, exit code: 1) before emitting logs ...)` and left no container. The fixture catches `DockerException`, `OSError` and `RuntimeError` and stops the container in a `finally` that covers start and yield.

All three are fixture errors that name Kafka, not skips. After the timeout run `docker ps` listed no container besides the stack's own.

## Gates
- Rerun on the final code, one command at a time: `ruff check .` All checks passed; `ruff format --check .` 506 files already formatted; `mypy` no issues in 502 source files; the 7 new tests pass (5.37 s). The full `pytest` (2957 passed, 6 Redis errors) ran just before the review fixes, which touched only test names, the fixture and docs.
- Before the fixes: `ruff check .` All checks passed; `ruff format --check .` 506 files already formatted; `mypy` no issues in 502 source files.
- `pytest -m "not db and not redis"` → 2367 passed, 596 deselected; `--collect-only` lists 0 tests of the new module.
- `pytest -m e2e` → 66 passed, 5 errors; full `pytest` → 2957 passed, 6 errors. The errors are Redis connection errors (`Connect call failed ('127.0.0.1', 6379)`) in `tests/e2e/test_worker_arq.py` and `tests/integration/db/test_health_probes.py::test_redis_that_answers_is_up`. `pytest tests/e2e/test_worker_arq.py` on `main` gives the same errors (3 of them in the run that stopped at the first failure, 1 passed): this machine has no Redis on `localhost:6379` for the tests. Not caused by this change.

## Not verified
- CI: the draft PR's CI result and the minutes it adds (the job runs a plain `pytest`, so it starts the broker). Read it on the PR.
- `POST /api/v1/search` for the uploaded phrase: the stored rows are the check here; search over an upload was run by hand in RAG-7.1.
- The consumer as its own process (`--consume-documents`), real Ollama embeddings, and a run on a machine without the `apache/kafka:4.3.2` image already pulled (the first pull is not timed).
- The 6 Redis-dependent tests above.
