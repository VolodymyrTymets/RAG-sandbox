# RAG-5.3 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr - 2026-12-15

Pattern followed: `api/app/services/eval/dataset_reviewer.py` (a service class with static methods and result dataclasses beside it, `api-service-classes.md`) for the scoring;
`api/tests/integration/db/test_db_document_store_service.py` (the real `DocumentConsumerService` over `FakeEventConsumer` and `SqlDocumentStore` on a real Postgres) for the ingestion in the test;
`api/tests/utils/markers.py` + `tests/conftest.py` (a level comes from the folder) for the new level. The search is `RetrievalService.search` (`app/services/chat/retrieval.py`), called directly as
`POST /search` does. Unlike the chat (`ChatService.retrieve`) it does not apply `RETRIEVAL_MAX_DISTANCE` (ADR-123): the scores are of raw retrieval (spec question 2, stated in ADR-128).
New pattern: a fourth test level, `eval`, and an eval run that ingests its own database: ADR-129. The metric definitions: ADR-128. Branch: `feat/RAG-5.3-retrieval-eval-test`.

## Contract changes
- boundary: none for users: no CLI flag, no HTTP change. New developer surface: `pytest tests/eval` (`eval` marker in `pyproject.toml`, an ask-first path, spec question 6).
- data: none. The test writes only into its own container database, dropped after the module.
- generated output: none (`openapi.json` untouched; `test_openapi_stale` must pass).

## Requirements (ordered, each independently verifiable)

### R1 — Scoring service and the one matching rule (S)
- files: `api/app/services/eval/retrieval_scorer.py` (new): `Searcher` protocol (`async search(question, k) -> list[RetrievedChunk]`), `@dataclass(frozen=True)` `CaseScore(case, rank)` (`rank` 1 to k or `None`)
  and `RetrievalReport(k, scores, left_out)` with `recall`, `mrr`, `misses`; `NothingToScoreError`; class `RetrievalScorer(searcher, k)` with `async score(dataset) -> RetrievalReport`,
  static `contains_excerpt(content, excerpt)` (the rule now in `DatasetReviewer._in_a_chunk`), static `rank_of(chunks, source)`, static `render(report, header)`.
  `api/app/services/eval/dataset_reviewer.py` (change: `_in_a_chunk` calls `RetrievalScorer.contains_excerpt`, so one rule serves 5.2 and 5.3; behaviour unchanged).
- layer: service (`eval/`), `api-service-classes.md` rules 1 to 5.
- test: `api/tests/unit/test_retrieval_scorer.py` with a hand-written fake `Searcher`: ranks 1, 3 and a miss give recall 2/3 and MRR 4/9 (`pytest.approx`); same text in another file is a miss; the excerpt in two
  chunks counts the first; trailing spaces trimmed; fewer than k chunks; not-answerable cases never reach `search` and are counted in `left_out`; all-unanswerable raises `NothingToScoreError`; `render` lists each miss with both its id and its question.
  `test_dataset_reviewer.py` and `test_cli_review_golden_dataset.py` run unchanged.
- executed how: the unit tests, `ruff check`, `ruff format --check`, `mypy` from the command map.
- risk: none.

### R2 — The `eval` test level, collected only when asked for by path (S)
- files: `api/tests/utils/markers.py` (change: `eval` joins `LEVELS` and always gets `db`, so the command map's `-m "not db and not redis"` leaves it out too; new pure `eval_requested(args, invocation_dir, eval_dir) -> bool`),
  `api/tests/conftest.py` (change: the public hook `pytest_ignore_collect` ignores `tests/eval` unless `eval_requested(config.invocation_params.args, ...)`), `api/pyproject.toml` (change, ask-first path, needs the signature:
  register the `eval` marker, which `--strict-markers` needs; no `addopts` change), `api/tests/unit/test_marker_assignment.py` (change: new cases).
- layer: test infrastructure.
- why a path and not `-m`: a `-m` that never names `eval` (`-m db`, `-m "not e2e"`) is true for a test marked `eval` and `db`, so it would run it. A path cannot be matched by accident.
- test: `test_marker_assignment.py`: `("eval", "test_a.py")` gives `["eval", "db"]`; `eval_requested` is true for `tests/eval`, `tests/eval/test_x.py::test_y` and, from `api/`, `tests/eval`; false for no argument, `tests`, `tests/unit`, `-m eval`
  alone (parametrised, with ids; options are skipped).
- executed how: `uv --directory api run pytest --collect-only -q` and the same with `-m db`, `-m "not e2e"`, `-m "not unit"`, `tests` and the unit command from the map: none lists an eval test; `... pytest tests/eval --collect-only -q` lists it;
  `--strict-markers` accepts the marker. All outputs go into `verification.md`.
- risk: `config.invocation_params.args` differs from what I believe (relative paths, `rootdir`). Cheapest check: the collect-only runs above, done first, before R3 builds on it.

### R3 — Ingested database fixture and the eval test (M)
- files: `api/tests/utils/eval/ingestion.py` (new: `ingest_corpus(settings, database_url, embeddings) -> ConsumeSummary`: one `document.added` event per `CorpusPublisherService.list_corpus` file with its sha256, a `FakeEventConsumer`, the real
  `DocumentConsumerService` and `SqlDocumentStore`, as the precedent does; chunk size, overlap and batch size from `Settings`), `api/tests/eval/conftest.py` (new: module fixture `eval_settings` = `Settings(_env_file=<api>/.env)` by absolute path, built once, because the autouse `isolated_settings_env` of `tests/conftest.py` empties the
  environment and changes into a temp directory for every test body, so a `Settings()` built there would ignore `api/.env` and a variable given on the command line, and the same object is handed to the ingestion, the search and the report header; SYNC module fixture `ingested_database_url` over `module_database_url` and `eval_settings` that runs `asyncio.run(ingest_corpus(...))`, as `tests/utils/db.py` does with `asyncio.run(seed_database(...))` (an async module fixture would clash with `asyncio_default_fixture_loop_scope = "function"`; the engine and session factory of the search are built inside the test, on its own loop); the session factory of the search is built from `eval_settings.model_copy(update={"database_url": ingested_database_url})`, never from `eval_settings.database_url` (that is the dev database in `api/.env`);
  `forbid_cloud_tracing(os.environ)`; the real `create_embeddings(settings)`; fails with the `FETCH_HINT` when the corpus folder is missing), `api/tests/eval/test_eval_retrieval.py` (new).
- layer: tests (level `eval`).
- test: the eval test checks the setup first (AC5): `meta.reviewed`, `PassagePicker.corpus_digest` equal to `meta.corpus_digest`, stored documents equal to the corpus files, chunks above 0; then `RetrievalScorer(RetrievalService(...), 5).score(dataset)`;
  first asserts the engine's database name is the module database's, not the dev one; then asserts only that the report scored every answerable case and recall and MRR are between 0 and 1; prints the report (header: k, `chunk_size`/`chunk_overlap`, embedding model, `ollama_emb` host and port, corpus digest) with `capsys.disabled()` and records `recall_at_5`, `mrr_at_5`, `scored`, `left_out` with `record_property`.
  `api/tests/integration/db/test_db_ingest_corpus_helper.py` (new): `ingest_corpus` over a 2-file tmp corpus and `FakeEmbeddings` on the real Postgres: 2 documents and their chunks stored, the same hashes read again store nothing twice. It runs in the normal `db` suite, so the fixture is proved without Ollama.
- executed how: R3 of the run (below).
- risk: the ingestion takes minutes (the runbook says so for 6489 chunks), and Ollama or Docker down must fail with a clear line, not hang. Cheapest check: the first real run times it; `OLLAMA_EMB` on a closed port must fail in seconds.

### R4 — The real run, ADRs and docs (S)
- files: `docs/features/RAG-5.3/verification.md` (new), `docs/decisions/ADR-128-retrieval-metrics.md` (new), `docs/decisions/ADR-129-eval-test-level.md` (new), `docs/RUNBOOK.md`, `docs/ARCHITECTURE.md`, `docs/DOMAIN_GLOSSARY.md`, `spec.md` (ACs checked).
- layer: docs, evidence.
- test: none new; the whole unit set, the new db test and `test_openapi_stale` pass.
- executed how: Docker up, Ollama running with `bge-m3`, corpus fetched: `uv --directory api run pytest tests/eval` twice (AC10), then once with `OLLAMA_EMB=http://localhost:1` (must fail in seconds; the failure message or the report header must name `localhost:1`, or the run is not evidence that the variable reached the test), then `pytest --collect-only -q` (AC6),
  `--review-golden-dataset` on the real files (AC8, exit 0). Output, durations and exit codes go into `verification.md`. The numbers are reported, not judged: this is not run 0.
- risk: none beyond R3.

## Docs to update in this PR
- [ ] docs/features/RAG-5.3/spec.md (acceptance criteria checked off), `verification.md`
- [ ] docs/ARCHITECTURE.md: repo layout row `api/tests/` (`eval/` level) and section 7 "Golden dataset" (the eval test); "Planned" loses the retrieval runner (Ragas and Langfuse stay)
- [ ] docs/DOMAIN_GLOSSARY.md: Recall@5, MRR@5, Rank (of a case), Eval test
- [ ] docs/decisions/ADR-128: the two definitions, top 5 only, first match counts, not-answerable cases not scored, raw retrieval (rejected: apply `RETRIEVAL_MAX_DISTANCE`, it mixes the chat's threshold into the retrieval score); settles ADR-127's open point
- [ ] docs/decisions/ADR-129: the `eval` level, collected only when a command-line argument is a path into `tests/eval` (public hook `pytest_ignore_collect`), its own database with an ingestion in the test (an `eval` level against `api-conventions.md` rule 6, which lists three levels; rejected: the dev database, whose state and soft-deleted vectors the runbook warns about; a CLI command)
- [ ] docs/RUNBOOK.md: "Scoring retrieval": prerequisites (Docker, Ollama with `bge-m3`, corpus), the command, the time it takes
- [ ] E2: `.claude/rules/api-project-structure.md` calls `eval/` "drafting only"; `api-conventions.md` rule 6 and `testing-python.md` know no `eval` level; filed in the PR body with the `CLAUDE.md` command-map row `pytest tests/eval` (those paths need a human edit, C3: done in this PR at the maintainer's explicit request, commit e302757)

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| The ingestion in the test differs from the real one (no Kafka, a fake consumer), so the scored index is not the one the app builds | scores describe another index | it runs the real `DocumentConsumerService` and `SqlDocumentStore`; verification.md compares its chunk count with the runbook's 6489 |
| The metric definitions become the frozen baseline (P2); the test has no floor, so nothing fails if search gets worse | an arbitrary choice locked in; a regression passes | ADR-128 states them with alternatives; the floor is 5.6's, from run 0; both said in the PR body |
| The run is slow (minutes of embedding, a container) and a developer runs it by accident | wasted time | not collected without its path (AC6), proven by `--collect-only` with the `-m` expressions that would have caught it |
| Moving the matching rule out of `DatasetReviewer` changes what 5.2 reports | a reviewed file starts failing the review | R1 leaves the 5.2 tests untouched; R4 runs the review command on the real files |
| The planner may use the HNSW index later, so the same question can return other neighbours than the exact scan (RAG-3.6) | AC10 fails on a bigger corpus | the two runs of R4 are compared; a difference is reported |

## Assumptions
- k is 5, fixed in code, equal to `RETRIEVAL_TOP_K` today; the test does not read that setting, so a changed chat setting cannot silently change the metric. Cases run one after the other (46 embedding calls).
- Chunk size, overlap, batch size and the embedding model come from `Settings()` (so `api/.env` applies, as in the app) and are printed in the report header.
- The test runs on the host with Ollama at `OLLAMA_EMB` from `api/.env`, and starts its own pgvector container (the existing `database_url` fixture, or `TEST_DATABASE_URL`). Memory (P4): one more Postgres container, no new model; bge-m3 is already on the host.
- Stage only the files this plan names (an untracked `dump.rdb` is in the repo root, rule A6). Estimate: R1 S, R2 S, R3 M, R4 S.
