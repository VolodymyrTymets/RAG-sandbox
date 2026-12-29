# RAG-7.4 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr · 2026-12-29

Pattern followed: the disposable containers of `api/tests/utils/neo4j.py` and `tests/utils/redis.py` with their session fixtures in `api/tests/conftest.py` (`graph_target`, `redis_target`), and the image pin test `tests/unit/test_neo4j_image.py`; the e2e level of `tests/e2e/test_worker_arq.py`; the real consumer path of `tests/utils/eval/ingestion.py` (real `DocumentConsumerService` and `SqlDocumentStore`, fake event source, which this ticket replaces by the real one); the upload flow of `tests/integration/http/test_http_documents.py`. Branch `feat/RAG-7.4-kafka-e2e` from `main` (A1). One PR, draft. No precedent for a Kafka container, but the shape is the Neo4j one, so no ADR (D1).

## Contract changes
- boundary: none. No route, event, setting or topic changes.
- data: none. No migration; each test uses a copy of the template database and its own topic.
- generated output: none (`api/openapi.json` stays; the stale-OpenAPI test proves it).
- dependencies and markers: none. `testcontainers.community.kafka` ships in the installed `testcontainers` 4.15.0 and its `kafka` extra adds nothing, so `pyproject.toml` and `uv.lock` stay as they are (T3, C2); no new marker (see R1). If R1 shows an extra is needed, stop and ask.
- CI: `.github/workflows/ci.yml` runs a plain `uv run pytest`, which collects `tests/e2e`, so **merging this PR puts the Kafka container into CI on every PR** without a CI file being edited (T4 is not touched, but the effect is real). A human decides whether that is wanted; if not, the exclusion is a separate CI PR (spec, question 4).

## Requirements (ordered, each independently verifiable)

### R1 — A Kafka container and a round trip through the real clients (M)
- files: `api/tests/utils/kafka.py` (new: `KAFKA_IMAGE`, `KafkaTarget(bootstrap_servers)`, `new_kafka()`, `fail_without_docker`), `api/tests/conftest.py` (change: session fixture `kafka_target`; unlike `graph_target`, the container is built inside the guarded block and `start()` and the `yield` sit under one `try/finally: stack.close()` as in `redis_target`, and both `DockerException` and `TimeoutError` (a wait strategy that runs out) become `pytest.fail` with a Kafka message, so the registered `stop` always runs), `api/tests/unit/test_kafka_image.py` (new: the image is the compose file's, as `test_neo4j_image.py`), `api/tests/e2e/test_ingestion_real_kafka.py` (new: the fixture `ingest_settings` (unique topic and group `<name>.<hex>`, `kafka_poll_seconds` 0.5, the module database, a `tmp_path` corpus that **always holds at least one `.md` file**, because `run_document_consumer` returns 1 before any event when the folder has none; it requests `kafka_target` before `module_database_url`, so a dead Docker names Kafka first) and the round-trip test).
- layer: tests only. No new marker: `markers_for` knows only the database and Redis fixtures, so a test with `kafka_target` alone would be selected by the command map's `pytest -m "not db and not redis"` and start a container. Every test of the module therefore requests the module's `ingest_settings` fixture (R2), which needs the database fixture and gives each test its unique topic and group; that keeps the module out of that command. R5 proves it with `--collect-only`. The `e2e` marker's text in `pyproject.toml` says "as its own process"; this module runs the app and the consumer in-process, as `test_worker_arq.py` already does, and the text is left alone (C1).
- test: the round trip (AC1): `ensure_topic` then `publish` of a `DocumentAdded` on a unique topic, a `KafkaEventConsumer` of a new group polls the same key and JSON bytes and commits; the pin test.
- executed how: `uv --directory api run pytest tests/unit/test_kafka_image.py` and `uv --directory api run pytest tests/e2e/test_ingestion_real_kafka.py::test_a_document_added_event_makes_the_round_trip_through_a_real_broker` (two commands, no `-k`); `docker ps` shows no leftover container afterwards.
- risk: the apache image advertises one address, but the mapped host port is known only after start. First experiment: start it with a command that waits for a script written after start, as `KafkaContainer.tc_start` does, then `exec /etc/kafka/docker/run` with `KAFKA_ADVERTISED_LISTENERS` set to the mapped port. If that does not work in about an hour, use `KafkaContainer(image="confluentinc/cp-kafka:7.6.0").with_kraft()`, drop the pin test (the image is then not the compose one) and say so in the PR.

### R2 — The corpus flow on the real broker (M)
- files: `api/tests/e2e/test_ingestion_real_kafka.py` (change: a fixture for `WordEmbeddings` of 1024 slots and `run_ingest(n)`, which runs the real `run_document_consumer` with a `KafkaEventConsumer` that sets `stop` after `n` commits, under `asyncio.timeout`, turns a `TimeoutError` into `pytest.fail` naming the expected commit count and the keys and offsets committed so far (as `worker_logs` does), and asserts exit status 0 (not the "no Markdown" 1); tests for AC2, AC3, AC6).
- layer: tests only; reuses `tests/utils/word_embeddings.py`, the `db_engine`/`module_database_url` fixtures and `CorpusPublisherService`.
- test: AC2 (two files stored, chunk vectors of length 1024, summary 2/0 skipped), AC3 (after the commits a third event is published; a second consumer of the same group gets that third event first, by key and offset, which a slow fetch cannot fake; a new group reads all three), AC6 (`producer.send_and_wait` of bad bytes, the only send the aiokafka stub declares and one that waits for the acknowledgement, then a valid event: skipped then stored).
- executed how: `uv --directory api run pytest tests/e2e/test_ingestion_real_kafka.py -k "corpus or offsets or bad"`; a `psql` of `documents` and `chunks` on the module database is not needed, the test reads them.
- risk: group join latency makes a bounded wait flaky. Cheapest check: run the module 10 times in a loop and record the slowest.

### R3 — The admin upload flow on the real broker (M)
- files: `api/tests/e2e/test_ingestion_real_kafka.py` (change: fixture `upload_app` = `create_app(Settings(..., kafka_bootstrap_servers=...))` with `monkeypatch.setattr("app.main.KafkaEventPublisher", KafkaEventPublisher)` to undo the autouse fake, and `running_client`; the seeded admin signs in through `tests/utils/auth.py`; tests for AC4 and AC5).
- layer: tests only.
- test: AC4 (202, `uploads/<name>.md` stored with live chunks whose text contains a phrase only the upload holds), AC5 (second upload of the name with other bytes: old chunks `deleted`, new live, counts exact; then the consumer runs again in a **new group** from the earliest offset until 2 commits: the first event is skipped on its hash, the second is already stored, summary `0 chunks, 1 already stored, 1 skipped`, and the live chunks are unchanged: the stale event never brings the old text back).
- executed how: `uv --directory api run pytest tests/e2e/test_ingestion_real_kafka.py -k upload`. The search route is called too if `app.state.embeddings` can be replaced by `WordEmbeddings` after `create_app` (one line, checked in the test); if not, the stored rows are the check and `/search` is listed under "Not verified" (the route and ingestion are tested separately by 7.1).
- risk: the app's lifespan closes the publisher, so the test closes the client before it asserts on the consumer's end (or runs the consumer first). Order is proven by the test, not assumed.

### R4 — Docs (S)
- files: `docs/RUNBOOK.md` (change: the e2e Kafka tests, `-m e2e`, Docker needed, image pull and time, no Ollama), `docs/ARCHITECTURE.md` (change: the `api/tests/` row names the real-broker e2e; "Planned, not built yet" drops 7.4), `docs/EVALUATION.md` (no change: no score moves), `docs/features/RAG-7.4/spec.md` (criteria checked off), `docs/features/RAG-7.4/verification.md` (new).
- layer: docs, same PR (E1). No glossary entry: no new domain noun. No ADR: the pattern is the Neo4j container's.
- test: none; names grepped against the code.
- executed how: grep each new name in `docs/`.
- risk: none.

### R5 — Run it all and record it (S)
- files: `docs/features/RAG-7.4/verification.md`.
- executed how: `uv --directory api run ruff check .`, `ruff format --check .`, `mypy`, `pytest -m "not db and not redis"`, `pytest -m e2e`, the full `pytest` once; `pytest -m "not db and not redis" --collect-only -q` lists no test of the new module (R1); the new module 10 times in a row (stability); one deliberate break, undone: point AC3's second consumer at a new group and see the test fail (B5, the failing-then-passing proof for a test-only change); a run with `DOCKER_HOST=unix:///nonexistent` fails with the Kafka message and no skip, and one run with a startup timeout of a second (a temporary edit of the fixture, undone) fails with the Kafka message and leaves an empty `docker ps` (AC7); `docker ps` afterwards; the draft PR's CI result and the minutes it adds to the job (recent runs: about 4 to 5 minutes, limit 20), with the extra image pull if the cp-kafka fallback was used. Real output pasted (B2).
- risk: Docker or the 1 GB-class image not available here: then under "Not verified", never claimed.

## Docs to update in this PR
- [ ] docs/features/RAG-7.4/spec.md (acceptance criteria checked off), verification.md
- [ ] docs/RUNBOOK.md, docs/ARCHITECTURE.md
- [ ] not needed: DOMAIN_GLOSSARY (no new term), EVALUATION (no score), an ADR (no new pattern)

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| The apache/kafka image cannot advertise a dynamic host port | R1 falls back to cp-kafka: a new 1 GB pull, a broker that is not the compose one | the first hour of R1, before any other file |
| CI picks the tests up through the plain `pytest` and the job gets slower or flaky | every PR carries a broker | R5 reads the draft PR's CI time; a human decides to keep it or to exclude it in a CI PR |
| Timing: group join and fetch on a cold broker make a bounded wait flaky | a flaky e2e test, which B3 and testing rule 17 forbid re-running until green | 10 runs in a loop in R2; the poll bound is a measured value, not a guess |
| Kafka and Postgres containers together on the 16 GB machine (P4) | slow or swapping run | `docker stats` during the run; the broker's heap is capped in the container env (`KAFKA_HEAP_OPTS`, as compose) |

## Assumptions
- The scope row is the whole ticket: "an automated test sends a document through the whole flow on a real broker and checks the stored result".
- Embeddings are `WordEmbeddings`, the only fake; Ollama is the boundary (testing-python rule 9). Real bge-m3 stays the eval's job.
- The consumer runs in-process (spec, question 2). The upload page and the browser are out; the route is the flow's first step.
- No CI file is edited (T4), but the CI job will run these tests (Contract changes, CI). Sizes: R1 M, R2 M, R3 M, R4 S, R5 S: about one day, so one PR (F2 checked: no auth decision, no client data, no architectural boundary crossed).
