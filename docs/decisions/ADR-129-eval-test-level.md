# ADR-129 — Evaluation runs as an `eval` test level on its own ingested database

- **Date:** 2026-12-15
- **Status:** accepted; amended by ADR-131 (a full run adds its scores to a committed file)
- **Deciders:** maintainer (chose a test over a CLI command and an own database at the plan approval of RAG-5.3)
- **Ticket:** RAG-5.3

## Context
The retrieval scores (ADR-128) must run the same way on a laptop and later in a GitHub Action, on an index whose state is known. The runbook warns that a development database can hold soft-deleted vectors and files replaced since the first ingest, which would change the scores.

## Decision
- **Where:** `api/tests/eval/`, a fourth level beside `unit`, `integration` and `e2e`. `markers_for` gives it `eval` and `db`, and `eval` is registered in `pyproject.toml`.
- **Collected only on a path.** `tests/conftest.py` ignores `tests/eval` through the public `pytest_ignore_collect` hook unless a command-line argument is a path into it (`eval_requested`). A `-m` expression cannot be the switch: `-m db` or `-m "not e2e"` is true for a test marked `eval` and `db`. A plain `pytest`, `pytest tests` and CI therefore never start it. Run it with `uv --directory api run pytest tests/eval`.
- **Its own database.** The test copies the migrated template, then ingests every file of the corpus with the real embedding model through the real `DocumentConsumerService` and `SqlDocumentStore`; only the event source is a fake (`FakeEventConsumer`). The search reads that database, never the `DATABASE_URL` of `api/.env`.
- **The settings of the app.** The test reads `api/.env` by absolute path, once per session, because the autouse isolation fixture empties the environment for each test body. The report prints chunk size, overlap, the embedding model and its address.
- **A broken setup fails, never skips:** an unreviewed dataset, a corpus digest that is not the dataset's, Docker or Ollama down, stored documents that are not the corpus files.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| A CLI command (`--eval-retrieval`) | not runnable by a CI job as a test; the maintainer chose a test |
| The development database | its state is whatever was ingested before; scores would not be comparable (P2) |
| Marking it `e2e` | `-m e2e` would then start a minutes-long ingestion |
| A `-m "not eval"` in `addopts` | any other `-m` replaces it and can select the test by accident |

## Consequences
- Positive: one command, comparable runs, ready for a CI job with Docker and Ollama.
- Accepted cost: each run embeds the whole corpus (minutes). Memory (P4): one more Postgres container; bge-m3 is already on the host.
- Conflict with `.claude/rules/api-conventions.md` rule 6 (three levels) and `testing-python.md`: the rule files and the `CLAUDE.md` command map were updated in this PR at the maintainer's request (rules `api-conventions` 6, `api-project-structure`, `testing-python` 20).

## Revisit when
A CI job runs it and the ingestion time is too long (then cache a dump of the ingested database).
