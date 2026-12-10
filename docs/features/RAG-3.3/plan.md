# RAG-3.3 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr · 2026-12-09 

Pattern followed: `api/app/core/events.py` + `api/app/services/corpus_publisher.py` (RAG-3.2): a protocol, a Kafka
implementation that connects on first use with an injectable factory, the same two errors (`EventBusUnavailableError`,
`EventBusRejectedError`), a service built from its boundary like `HealthService` (no `AsyncSession`, so no commit), the
fake in `api/tests/utils/events.py`, and a command in `api/app/cli.py`. The consuming side is new, the pattern is not,
so ADR-118 records the decisions, not a pattern. Branch (made at `/implement`, not now): `feat/RAG-3.3-chunk-consumer`.
The scope breakdown gives no value for size and overlap, hence open question 3 of the spec.

## Contract changes
- boundary: the consumer reads `document.added` as defined by ADR-115 (`DocumentAdded`); no change to it. New consumer
  group `KAFKA_INGEST_GROUP_ID` (default `document-ingestion`). No HTTP change, so `api/openapi.json` is not regenerated.
- data: **persisted shape decided here, written by 3.4:** `chunks.metadata = {"headings": [<outermost>, ..., <own>]}`;
  `chunks.chunk_index` counts from 0 per document. 3.4, 4.3 (sources) and 6.6 (filters) depend on it. No migration.
- dependency: `langchain-text-splitters` (runtime, approved by the maintainer 2026-12-09), added with `uv add`; the lockfile is
  never edited by hand (T3). `api/pyproject.toml` is an ask-first path: the signature on this plan is that approval.
- infra: new compose service `ingest` (`docker-compose.yml` is ask-first: the signature covers it); `./api/assets/corpus`
  mounted read-only into it (ADR-114 follow-up).
- settings added: `CHUNK_SIZE` (1000), `CHUNK_OVERLAP` (200), `KAFKA_INGEST_GROUP_ID`.

## Requirements (ordered, each independently verifiable)

### R0 — Spike: the splitter on the real corpus, a consumer on the real broker (S)
- files: none in the repo; scripts in the scratchpad, run with `uv --directory api run python -I`.
- behaviour: (a) in a scratchpad copy of `api/pyproject.toml`, `uv.lock` and `.python-version` (uv has no dry run for `add`),
  `uv --directory <scratch> add langchain-text-splitters`, then diff the lock: version, Python 3.14, what else it pulls;
  (b) split all 193 files with `#` to `####`, size 1000, overlap 200: print chunk count, min/median/max length, and whether
  a `#` inside a code fence became a heading; (c) `docker compose up -d kafka`, read the retained `document.added`
  events with an `AIOKafkaConsumer` (group id `rag-3.3-spike`, `enable_auto_commit=False`); then `docker compose stop kafka`
  **while it sits in `getmany`** and record whether it raises or returns `{}` and only logs (aiokafka 0.15's fetcher retries
  a lost broker, `fetcher.py:746-753`, so I expect `{}`).
- gate: if (a) pulls something heavy or lacks Python 3.14 support, or (b) shows fences read as headings that no setting
  fixes, stop and report (C2, B4). Output goes in the PR body; if the numbers argue against 1000/200, ask.

### R1 — Dependency, settings, consumer stubs (S)
- files: `api/pyproject.toml` and `api/uv.lock` (via `uv --directory api add langchain-text-splitters`), `api/app/config.py`
  (change: three settings; a validator refuses `chunk_overlap >= chunk_size`), `api/stubs/aiokafka/__init__.pyi` and
  `errors.pyi` (change: `AIOKafkaConsumer`, `ConsumerRecord`, `TopicPartition`, `commit`, `getone`, copied from the
  installed source so strict mypy passes with no suppression, S3), `api/tests/conftest.py` (the names join the variables
  `isolated_settings_env` clears), `api/.env.development.example` and `api/.env.example` (commented).
- layer: config, types.
- test: `api/tests/unit/test_config.py`: defaults; overlap at or above size refused naming both; zero or negative
  refused; blank group id refused.
- executed how: `uv --directory api run mypy` strict, then the unit tests.
- risk: no type information in the library (a stub would be needed); R0 finds out first.

### R2 — The chunker (M)
- files: `api/app/services/chunking.py` (new: frozen `ChunkDraft(source_path, chunk_index, headings, content)` and
  class `MarkdownChunker(size, overlap)` with `chunk(source_path, text) -> list[ChunkDraft]`),
  `api/tests/unit/test_chunking.py` (new).
- layer: service, pure (no I/O, no session): the file read is R4's, so the chunker is testable with strings.
- behaviour: `MarkdownHeaderTextSplitter` on `#` to `####` with `strip_headers=False` (the heading line stays in the text,
  it is what a reader of the answer sees), then `RecursiveCharacterTextSplitter.split_documents` so overlap applies inside
  a section (documented library behaviour); `headings` built from the splitter's `Header 1..4` metadata in order;
  `chunk_index` renumbered 0..n-1 over the whole file; empty pieces dropped.
- test: nested headings give the full path; text before the first heading has `[]`; a `#` comment inside a fence is
  not a heading; a long section splits, every piece keeps the path, none is longer than size (ordinary text), consecutive
  pieces share at most the overlap; overlap does not cross `##` to `##`; empty file and headings-only file give `[]`;
  non-ASCII; indexes are 0..n-1. Parametrised where the behaviour is the same.
- executed how: the R0 script rerun against the real chunker over the 193 files: every file at least one chunk.
- risk: library behaviour differs from its docs (trailing `#`, setext headings); R0 (b) and the tests find it.

### R3 — The consumer seam (M)
- files: `api/app/core/events.py` (change: `EventConsumer` protocol and `KafkaEventConsumer`, same factory injection,
  same timeout constant and error mapping as the publisher; a `ConsumedEvent(topic, key, value, offset)` value object;
  `commit()` after each event), `api/tests/utils/events.py` (change: `FakeEventConsumer` feeding a list, recording
  commits, able to fail after k events), `api/tests/unit/test_events.py` (change: consumer cases).
- layer: `core`, next to `EventPublisher`.
- behaviour: `enable_auto_commit=False`, `auto_offset_reset="earliest"`, the group from settings; connects on first
  use; `KafkaConnectionError`, timeout and `OSError` become `EventBusUnavailableError` (message names
  `KAFKA_BOOTSTRAP_SERVERS`, never its value); another `KafkaError` becomes `EventBusRejectedError`; a non-Kafka error
  surfaces as itself (D5); `close()` is safe twice. A start that fails still stops the consumer, as the producer does.
- test: with a fake consumer (the one mocked boundary): options passed; outage and refusal map to their errors; commit
  gets the next offset; a second `start` starts no second consumer; `close` stops it; `poll` returns `None` when idle.
  Executed how: R6's real run.
- risk: group-join latency makes the first event slow; measured in R6.
- waiting ends: the protocol has `poll(timeout) -> ConsumedEvent | None`, built on `getmany(timeout_ms=..., max_records=1)`
  (signature copied into the stub from the installed source in R1), so an idle consumer returns to its caller about
  every second and can see `stop`. A blocking `getone()` is never used: it would ignore SIGTERM while idle (analyze gate).
- dead broker: if R0 confirms `getmany` returns `{}` for a lost broker, `poll` counts consecutive empty polls and, after
  about 10 s, makes one bounded metadata call (`asyncio.timeout(KAFKA_TIMEOUT_SECONDS)`); a connection error or timeout
  is `EventBusUnavailableError`, so AC5 holds. Unit test through the fake: a probe that fails makes `poll` raise. If R0 shows
  it raises by itself, this is dropped. Going on retrying forever instead would change AC5: that is yours to sign (F2).

### R4 — The consumer service (M)
- files: `api/app/services/document_consumer.py` (new: `DocumentConsumerService(consumer, chunker, corpus_dir, topic)`
  with `run(stop: asyncio.Event) -> ConsumeSummary`), `api/tests/unit/test_document_consumer.py` (new).
- layer: service, no `AsyncSession` (it writes nothing); takes the consumer as a protocol (python-core rule 10).
- behaviour: for each event: parse with `DocumentAdded.model_validate_json`; resolve `corpus_dir / source_path` and refuse
  one that is outside `corpus_dir` after resolving; read the bytes off the event loop (`asyncio.to_thread`); sha256 must equal
  `content_hash`; decode UTF-8; chunk; `logger.info` the `source_path` and count; commit. A bad event, a missing or
  unreadable file, a non-UTF-8 file or a hash mismatch is logged with the `source_path` (an unparseable event: the record
  key and offset instead; never content or the raw value, D8), counted in the summary, and committed so one bad file never
  blocks the partition (no dead-letter, out of scope). `EventBusError` is not caught here. The loop is
  `while not stop.is_set(): event = await poll(1s)`; the event in hand is finished, so an idle consumer stops within about 1s.
- test: `tmp_path` corpus: valid events give one count each and a commit each; bad JSON, a hash mismatch, a missing
  file, a `..` path and a symlink out are counted and committed and the next event still runs; `stop` set after one
  event ends the run with one commit; **`stop` set while the fake consumer is idle (its `poll` awaits `asyncio.sleep(0)`
  and returns `None`) ends `run()` with no extra commit**, inside `asyncio.timeout(...)` so a regression fails, not hangs; a broker error propagates; the log carries the path (or key
  and offset for an unparseable event) and no file text or raw value (`caplog`).
- executed how: R6.
- risk: a skipped-and-committed poison event is lost for good. Accepted for a sandbox and recorded in ADR-118.

### R5 — The command (S)
- files: `api/app/cli.py` (change: `--consume-documents` in the same exclusive group; `--check` and `--path` stay for
  `--export-openapi` only; SIGTERM and SIGINT set the stop event; a `consumer_factory` seam like `bus_factory`),
  `api/tests/unit/test_cli_consume.py` (new).
- layer: entry point.
- behaviour: builds `Settings` and the chunker, runs the service, prints `consumed N events, M chunks, K skipped` on
  exit 0; `EventBusError` prints one line to stderr and exits 1; the consumer is closed in `finally`.
- test: fake consumer through the seam: summary, exit codes, close called, signal sets stop; `test_openapi_export.py`
  and `test_cli_publish.py` stay green unchanged (AC9). Executed how: R6.
- risk: `argparse` restructuring changes the other commands; the existing tests are the guard.

### R6 — Compose service, real run, docs (M)
- files: `docker-compose.yml` (change: service `ingest`: `build` the `worker` target, `command: ["python", "-m",
  "app.cli", "--consume-documents"]`, `env_file: api/.env.development`, `environment: KAFKA_BOOTSTRAP_SERVERS: kafka:19092`,
  volume `./api/assets/corpus:/app/assets/corpus:ro`, `depends_on` kafka and db healthy, `stop_grace_period` 30s; fix the
  stale comment "Kafka: nothing connects yet", E2), `docs/decisions/ADR-118-chunking-and-ingest-consumer.md` (new; 117 is
  RAG-4.2's), docs below.
- layer: infra and docs.
- executed how: `docker compose up -d --build kafka ingest` (and what it depends on); `uv --directory api run python -m
  app.cli --publish-corpus` from the host; read `docker compose logs ingest` for 193 `chunked` lines per run of events
  (the topic still holds the 3.2 events: record the offsets before, as RAG-3.2 did); sum the counts; `docker stats
  --no-stream ingest` for P4; `docker compose stop ingest` **while idle**: exit code (0, not 137) and time, for AC6;
  `docker compose stop kafka` while it runs and record the exit and the one-line message. If `.env.development` or Docker
  is missing, these go under "Not verified" (B1).
- risk: see below.

## Verification and evidence
- Each requirement, on its own: `uv --directory api run ruff check .`, `ruff format --check .`, `mypy`,
  `pytest -m "not db and not redis"`; at the end `uv --directory api run pytest`, `-m e2e` (Docker) and
  `python -m app.cli --export-openapi --check`. Nothing under `client/` changes, so no TypeScript gate.
- Memory (P4): one more Python container, measured in R6 and written in ADR-118. Stage named files only (A6).

## Docs to update in this PR
- [ ] docs/features/RAG-3.3/spec.md (acceptance criteria checked off)
- [ ] docs/ARCHITECTURE.md: layout, data truth, key flow "Ingestion", Kafka boundary, "Planned" (3.3 built; 3.4 next)
- [ ] docs/DOMAIN_GLOSSARY.md: Chunk (heading path = `metadata.headings`), Ingestion consumer, chunk size / overlap
- [ ] docs/decisions/ADR-118: library, size/overlap, heading levels, metadata shape, skip-and-commit, the `ingest` service
      and its measured memory, the one-worker idea as an alternative; answers ADR-104's "revisit when ingestion is built"
      (why arq stays and Kafka gets its own process); a pointer line in ADR-104; ADR-115's follow-up marked resolved
- [ ] `api/README.md`, `docs/RUNBOOK.md`: run the consumer; what goes wrong (no corpus mount, group offsets, replay)

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| `langchain-text-splitters` lacks types or Python 3.14 support | a stub to write, or the dependency decision reopens | R0 (a), before any code |
| 1000/200 chars gives bad chunks (too many tiny ones, code cut in half) | weak baseline in Phase 5 | R0 (b) prints the distribution; values stay settings, tunable until 5.6 freezes them (P2) |
| The consumer process adds memory on a 16 GB machine | P4 | `docker stats` in R6; stop and report if it is large |
| A new long-running service crosses an architectural boundary (F2) | plan needs your explicit yes | named in the summary; the signature below is that yes |

## Assumptions
- The spec's open questions 3 to 6 stand as written until you change them. Retained 3.2 events are read again on the first start.
- Chunk drafts are only logged and counted in 3.3; 3.4 turns them into rows. Complexity: R0 S, R1 S, R2 M, R3 M, R4 M, R5 S, R6 M; one draft PR.

## Deviations found while implementing
- R0 confirmed both unknowns: `getmany` returns `{}` for 25+ polls with the broker stopped and never raises (so R3's probe stays), and
  `consumer.topics()` raises the base `KafkaError` when no broker is left, so the probe maps any `KafkaError` to unavailable (not "refused").
  `consumer.stop()` can raise `CancelledError` with the broker down; `close` bounds it and passes on only a cancellation of its own task.
- The two analyze advisories were taken in R1 and R3: the stubs hold `getmany` and `topics`; `ConsumedEvent` carries the partition and
  `commit(event)` builds `{TopicPartition: offset + 1}`. The `poll` argument is `wait_seconds` (ruff's async rule refuses `timeout`, S3).
- `CHUNK_OVERLAP=0` is allowed (spec AC7 amended). Heading-only pieces are dropped (6491 chunks in the spike, 6489 with the chunker).
- `DocumentConsumerService(consumer, chunker, corpus_dir)` takes no topic: the consumer is already bound to it.
- Added in R5/R6, not in the plan: the command checks the corpus has Markdown files before reading an event, and it configures the
  JSON logging (the first compose run printed nothing per file; found by running it).
- `api/.env.example` and `api/.env.development.example` carry the three new settings, but the git guard blocks staging `.env*` (rule A6),
  so those two edits are left unstaged for the maintainer, as in RAG-3.2.
- `FakeEventConsumer` owns a `stop` event set after its last event is committed, so tests end a run without polling.
- Not done, as in RAG-3.2: the e2e test with the `kafka` marker. `docker-compose.yml` was edited under the signature on this plan.
- Found in the self-review and fixed: an event whose `source_path` holds a NUL byte passed `DocumentAdded` and raised an uncaught `ValueError` in the file
  system call, so the process ended before the commit and `restart: on-failure` read the same event again for ever. It is now skipped and committed
  (`its path is not valid`), with the failing test first. The other malformed shapes tried (over-long name, bytes that are not UTF-8, a directory) were already handled.
- PR review: `app/core/events.py` became the package `app/core/events/` and `app/cli.py` the package `app/cli/` (one module per command,
  `--export-openapi` included). A move only: no definition changed but `OPENAPI_PATH` (one folder deeper) and `main`. Callers of
  `app.core.events` are unchanged; tests of the commands import from the new modules.
- PR review: the Kafka values that were module constants or literals (timeout, `acks`, idempotence, partitions, replication,
  offset reset, poll and idle-check waits) are `kafka_*` settings in `app/config.py`, each with a description. Same defaults.
