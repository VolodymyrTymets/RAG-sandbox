# RAG-3.2 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr - 2026-12-09

Pattern followed: `api/app/core/queue.py` (a protocol plus a real client that connects on first use, `QueueUnavailableError`
for an outage, the fake in `api/tests/utils/queue.py`) and `api/app/cli.py` (entry points that need the whole app).
Kafka calls follow `api/app/core/health.py` (`AIOKafkaAdminClient`, `KafkaError`). The pattern is new for Kafka
producing, not for the repo, so ADR-115 records the contract, not a pattern.
Branch: `feat/RAG-3.2-document-added-producer`.

## Contract changes
- boundary: new Kafka topic `document.added`; key `source_path`; value JSON `{"source_path", "content_hash"}`. Additive,
  no consumer yet; 3.3 and 7.1 depend on it. No HTTP change, so `api/openapi.json` is not regenerated.
- data: no database change. The corpus folder is read only.
- generated output: none. Settings added: `KAFKA_DOCUMENT_ADDED_TOPIC`, `CORPUS_DIR` (documented in
  `api/.env.development.example`, commented, as the other defaults are).

## Requirements (ordered, each independently verifiable)

### R0 — Spike: does aiokafka's producer work here? (S)
- files: none in the repo; a script in the scratchpad.
- behaviour: `docker compose up -d kafka`, send one record to a throwaway topic `rag-3.2-spike` (never `document.added`, so the dev volume and the counts of R5 stay clean) with `AIOKafkaProducer` (`acks="all"`, `enable_idempotence=True`)
  from `uv --directory api run python`, read it back, `docker compose stop kafka`. Record the output in the PR body.
- gate: if it fails, or Docker cannot start, stop before R1 and report (C2: another client is a new dependency; B1).

### R1 — Settings, event schema and aiokafka stubs (S)
- files: `api/app/config.py` (change: two settings), `api/app/schemas/document_events.py` (new: `DocumentAdded`),
  `api/stubs/aiokafka/__init__.pyi`, `admin.pyi`, `errors.pyi` (change: `AIOKafkaProducer`, `AIOKafkaConsumer`,
  `NewTopic`, `create_topics`, `describe_topics`, `TopicAlreadyExistsError`, copied from the installed source, so R5's
  tests pass strict mypy with no type-checker suppression, S3), `api/.env.development.example` and `api/.env.example` (the host file the command reads, both commented),
  `api/tests/conftest.py` (change: the two names join the variables `isolated_settings_env` clears).
- layer: config, schema, type stubs.
- test: `api/tests/unit/test_config.py` (defaults; blank topic refused; the `CORPUS_DIR` default resolves from the package, the way `cli.py` builds
  `OPENAPI_PATH`, so it is `<api>/assets/corpus` whatever the working directory is, since every command runs with
  `uv --directory api`), `api/tests/unit/test_document_events.py`
  (rejects an empty path, a path with `..`, a hash that is not 64 hex characters; round trip to JSON).
- executed how: `uv --directory api run mypy` (strict) accepts the stubs; the unit tests run.
- risk: the stubs drift from the library; check each signature against `.venv/.../aiokafka`.

### R2 — The event publisher seam (M)
- files: `api/app/core/events.py` (new: `EventPublisher` protocol, `KafkaEventPublisher` with a `producer_factory`
  argument and a lazy start, `EventBusUnavailableError`), `api/tests/utils/events.py` (new:
  `FakeEventPublisher`, records `(topic, key, value)`, records `ensure_topic` calls, can fail after k events).
- layer: `core`, like `queue.py`.
- behaviour: `acks="all"`, `enable_idempotence=True`; `publish` awaits the broker acknowledgement; `KafkaError` and
  `OSError` become `EventBusUnavailableError` with the original as `__cause__`; any other error surfaces as itself
  (rule D5); the message names the setting `KAFKA_BOOTSTRAP_SERVERS` and never its value. `ensure_topic(topic)` is a method of
  the `EventPublisher` protocol (so R4's test can fake it) and of `KafkaEventPublisher`; it uses the admin client, with
  the same timeout, and maps `KafkaError`/`OSError` to `EventBusUnavailableError` like `publish`. A request timeout
  (`request_timeout_ms`, from a constant of about 5 seconds) bounds a dead broker, so the command fails instead of hanging. `ensure_topic` creates the topic with 1 partition and ignores
  `TopicAlreadyExistsError` only (a topic that exists with another partition count is left as it is).
- test: `api/tests/unit/test_events.py` with a faked producer (the one mocked boundary, as in `test_queue.py`):
  acks and idempotence are set, an outage maps to the error, a non-Kafka error is not swallowed, `close` stops the
  producer, an unreachable broker raises `EventBusUnavailableError` within the timeout (a fake producer that never
  answers, with a short timeout), a second `publish` does not start a second producer; `ensure_topic`: a dead admin client raises
  `EventBusUnavailableError` within the timeout, `TopicAlreadyExistsError` is ignored, any other admin error surfaces
  as itself, and the message names `KAFKA_BOOTSTRAP_SERVERS` but not its value.
- executed how: covered by R5's real run.
- risk: aiokafka's producer on Python 3.14 is untried here; R0 settles it before any code.

### R3 — Walk the corpus and publish (M)
- files: `api/app/services/corpus_publisher.py` (new: class `CorpusPublisherService(publisher, topic)` with `list_corpus(dir)` and `publish(dir)`, built from its
  boundary like `HealthService` in `api/app/services/health.py`, the precedent for a service with no `AsyncSession`),
  `api/tests/unit/test_corpus_publisher.py` (new).
- layer: service (no database, so no session; it takes the publisher, rule 10 of python-core; a class, as services are).
- behaviour: `pathlib`, `rglob("*.md")` over regular files, symlinks skipped, sorted; hash with `hashlib.sha256`
  reading the bytes once; one `publish` per file, key and `source_path` the same string; returns the count; a missing
  or empty folder raises `CorpusMissingError` naming `./fetch-corpus.sh`; a failure after k events raises an error
  that carries k and N; an `OSError` reading a file raises an error naming the relative path and the k of N already
  acknowledged, which R4 prints on one line before it exits 1.
- test: `tmp_path` folders: N files give N events with the right key, path (nested, spaces, non-ASCII) and sha256;
  `.json` and `.png` ignored; order sorted; empty and missing folder; failure after 2 of 5 reports `2 of 5`; an unreadable file (a `chmod 000` file at position 3 of 5) reports its path and `2 of 5`.
- executed how: R4 and R5.
- risk: none.

### R4 — The CLI command (S)
- files: `api/app/cli.py` (change: `--publish-corpus` in a required mutually exclusive group with `--export-openapi`;
  `--check` and `--path` keep their meaning), `api/tests/unit/test_cli_publish.py` (new).
- layer: entry point.
- behaviour: builds `Settings`, `KafkaEventPublisher`, calls `ensure_topic` then `publish_corpus`, prints
  `published N events to document.added`, closes the publisher in `finally`; errors print one line to stderr, exit 1.
- test: the new file with `FakeEventPublisher` through a small seam in `main`; `api/tests/unit/test_openapi_export.py`
  stays unchanged and green (AC7).
- executed how: R5.
- risk: restructuring `argparse` could change `--export-openapi` behaviour; the existing tests are the guard.

### R5 — Real broker evidence and docs (M)
- files: `api/tests/utils/kafka.py` and an e2e test `api/tests/e2e/test_publish_corpus.py` (new; a Kafka container
  from the compose image `apache/kafka:4.3.2`, started like `utils/redis.py` starts Redis, with an env override),
  `api/tests/utils/markers.py` (change: a `KAFKA_FIXTURES` set, so a test that uses the Kafka fixture gets the `kafka`
  marker), `api/tests/unit/test_marker_assignment.py` (change: a `kafka` case), `api/pyproject.toml` (change: register the
  `kafka` marker; ask-first path, so the maintainer's signature on this plan is the approval for that one line),
  `docs/decisions/ADR-115-document-added-event.md` (new), docs below.
- layer: test and docs.
- test: the e2e test runs `python -m app.cli --publish-corpus` as a subprocess (the `e2e` marker means a project command
  as its own process), with `CORPUS_DIR=<tmp_path>` of 3 files and `KAFKA_BOOTSTRAP_SERVERS` set to the container, then
  reads 3 events back with a consumer: keys, values, one partition.
- executed how: `docker compose up -d kafka` (nothing else), then
  `uv --directory api run python -m app.cli --publish-corpus` on the real corpus: record the printed count (193) and
  read the topic back (`kafka-console-consumer.sh --from-beginning --timeout-ms` inside the container, counted with
  `wc -l`), against the end offsets of `document.added` read before the first run; a second run adds 193 more; then two
  failure runs, each with stderr and exit code recorded: after `docker compose stop kafka` the same command exits 1
  with one line, no traceback, within about 5 seconds; and with `CORPUS_DIR` set to an empty temp directory it exits 1
  with a message naming `./fetch-corpus.sh`. Docker must be running (it was not at plan
  time, it is now); if it cannot be, the e2e test and the run go under "Not verified" and the PR says so (B1).
- risk: see below.

## Verification and evidence
- Precondition for R5 (F2): a Kafka test needs Docker, so it must stay out of the unit gate; the `kafka` marker does that.
  Before R5's e2e test lands, the maintainer changes the unit row of `CLAUDE.md` (ask-first, I do not edit it) to
  `-m "not db and not redis and not kafka"`. If that has not happened when R5 starts, I stop and report (B4, F2); no
  other command is used in its place. Once changed, every gate runs the command map exactly as written.
- Per requirement, run on their own: `uv --directory api run ruff check .`, `uv --directory api run ruff format --check .`,
  `uv --directory api run mypy`, `uv --directory api run pytest -m "not db and not redis"`; at the end
  `uv --directory api run pytest` and `-m e2e` (Docker) and `uv --directory api run python -m app.cli --export-openapi --check`.
- Memory (P4): no new service; Kafka already runs (about 284 MiB, ADR-109). The producer is a short-lived process.
- Stage with named files only; `dump.rdb` and `.serena/` stay out (A6).

## Docs to update in this PR
- [ ] docs/features/RAG-3.2/spec.md (acceptance criteria checked off)
- [ ] docs/ARCHITECTURE.md: "API to Kafka" row, "Where data truth lives" (Kafka now carries `document.added`), "Planned"
- [ ] docs/DOMAIN_GLOSSARY.md: Event (`document.added`)
- [ ] docs/decisions/ADR-115: topic, key, payload, one partition, at-least-once, CLI trigger
- [ ] `api/README.md` and `docs/RUNBOOK.md`: how to run the command and what goes wrong (corpus missing, wrong port)

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| aiokafka's producer does not work on Python 3.14 or against this broker config | R2 needs another client, which is a new dependency (C2: stop and ask) | R0, before any code: start compose Kafka and send one record with a 10-line script in the scratchpad |
| The host cannot reach the broker (advertised listener, `set-ports.sh` ports) | the CLI hangs or times out | use `localhost:${EXPOSE_KAFKA_PORT}`; a request timeout and a clear message are in R2 (the timeout constant and its test) |
| `KafkaContainer` of testcontainers does not run `apache/kafka` (it expects the Confluent image) | no e2e fixture | try it in the scratchpad before R5; fallback is `DockerContainer` with the compose environment, or `TEST_KAFKA_BOOTSTRAP` pointing at the compose Kafka; any `pyproject.toml` or dependency change is asked first (C2, protected path) |
| The dev `kafkadata` volume already holds `document.added` events, so 193 and 386 are not the counts read back | wrong evidence | read the topic's end offsets before the first run and report the difference; the 3.3 consumer will see the retained events, and 3.5 dedupes |
| The payload (path and hash only) does not suit 7.1 uploads | 7.1 changes the contract | recorded as an assumption for you to confirm; a later field is additive |

## Assumptions
- CLI is the only trigger; payload is path and hash; one partition; at-least-once (spec open questions 1 to 5).
- The command runs on the host (`uv --directory api run ...`), because the corpus is not in the API image (ADR-114).
- Complexity: R1 S, R2 M, R3 M, R4 S, R5 M. One PR, one requirement, opened as a draft.

## Deviations found while implementing
- `ensure_topic` is called inside `CorpusPublisherService.publish`, after the corpus check, not by the CLI (R3 and R4): same
  effect, one place, and a test that a missing corpus never reaches the broker. `close` joined the `EventPublisher` protocol.
- R5's e2e test and the `kafka` marker are not done: the `CLAUDE.md` unit row was not changed (the plan's precondition), so
  per F2 I stopped there. The real-broker evidence is a recorded run (193 events, a re-run on a throwaway topic giving 386,
  a stopped broker, an empty corpus) in the PR body. `api/pyproject.toml`, `tests/utils/markers.py` and
  `test_marker_assignment.py` are untouched.
- The `KAFKA_BOOTSTRAP_SERVERS` of the maintainer's `api/.env` is not the port compose publishes (9092): the run needed it
  set on the command line. `api/.env.example` documents the two new settings, but the git guard blocks staging that file
  (rule A6), so that edit is left unstaged for the maintainer.
- Found in the self-review and fixed: `create_topics` does not raise for a refused topic (it returns a code per topic), so
  the first version ignored refusals; and every Kafka error was reported as "cannot reach Kafka". Now only connection and
  timeout errors are `EventBusUnavailableError`; any other Kafka error is `EventBusRejectedError`; the response is read.
  The stubs for a consumer, `TopicPartition` and `describe_topics` were removed (they were for the e2e test not written).
