# Plan — RAG-5.4.a

Approved-by: Volodymyr - 2026-12-16

Spec: `spec.md`. Branch: `feat/RAG-5.4.a-score-history` from `main` (RAG-5.4 is merged, #27).

## Precedent
The golden dataset: a Pydantic schema in `app/schemas/eval/`, a file class with an atomic write (`app/services/eval/golden_dataset_file.py`),
errors that name the location and not the values, unit tests on `tmp_path`. No new dependency.

## Rule conflict, decided
`testing.md` rule 6 says a test writes nothing outside a temporary directory, `testing-python.md` rule 7 says "No test writes into the repo", and AC4 has a full eval run append to the tracked `api/eval/scores.json`.
The maintainer chose (2026-12-16) to allow it for the eval level: R4 adds that one exception to both rules (`testing.md` wins where the two differ, so both need it), and ADR-131 records it.
Only that file, only from a full passing run; unit, integration and e2e tests still write nothing into the repo.

## Requirements (in order, one commit each; paths relative to `api/`)

### R1 — History schema, file and seed (M)
- Add `app/schemas/eval/score_history.py`: `RunSettings` (chunk size and overlap, stored chunks, corpus digest, embedding model, chat model,
  judge model, `top_k`, `max_distance`, k, Ragas version), `Scores` (the six), `ScoreEntry` (`recorded_at`, `commit`, `dataset_sha256`,
  `settings`, `scores`, `mean_score`, `answers_judged`, `answers_refused`, `new_baseline_reason: str | None`), `ScoreHistory` (`entries`).
  A validator rejects a `mean_score` that differs from the average of the six by more than 0.0001. Values are stored with 4 decimals.
- Add `app/services/eval/score_history_file.py`: `ScoreHistoryFile.load/append`, `ScoreHistoryError`.
- Add `eval/scores.json` with the two RAG-5.4 runs, commit `471d14f`. Source of every seeded field:
  - six scores, judged 37, refused 3: `docs/features/RAG-5.4/verification.md` (R4 run 1 and run 2)
  - `dataset_sha256`: sha256 of `git show 471d14f:api/eval/golden_dataset.json`; full corpus digest: that file's `meta.corpus_digest`
  - chunk 1000/200, 6489 chunks, models, `top_k` 5, `max_distance` 0.55, k 5, Ragas 0.4.4: `verification.md`, `EVALUATION.md`, `app/config.py` at `471d14f`
  - `recorded_at`: the date 2026-12-15 at 00:00 UTC, `commit` `471d14f`; ADR-131 says the time of day was not recorded
- Test: `tests/unit/test_score_history_file.py` (round trip, order kept, missing and invalid file, wrong mean, failed write leaves the file).
- Execute: load the committed file with a one-line `uv run python -c` and print both entries.

### R2 — The regression check (M)
- Add `app/services/eval/score_regression.py`: `ScoreRegression.problems(previous, newest) -> list[str]`, the allowed drops as constants,
  refused count, comparability (`settings` and `dataset_sha256` equal; the commit is not part of it), baseline reason.
- Tests: `tests/unit/test_score_regression.py` (each rule, the exact-limit edge with a float epsilon) and
  `tests/unit/test_committed_scores.py` (loads `eval/scores.json`, at least two entries, no problem).
- Execute: append a deliberately worse entry to the committed file and run the test (fails, naming the values), restore it with
  `git checkout -- api/eval/scores.json`, show `git diff --exit-code api/eval/scores.json` empty and the test passing.

### R3 — Split the eval test (M)
- Add `tests/eval/conftest.py` with the shared fixtures, **session**-scoped: `progress`, `eval_settings`, `golden_dataset`, the eval database
  (made from `database_url` and `template_database`, as `module_database_url` does), `ingested_settings`; `engine` stays per test.
- `git mv test_eval_retrieval.py test_eval_search.py`; move the answer test and `chat_host_ready` to `test_eval_answer.py`. Bodies unchanged.
- Test: `pytest --collect-only` lists both on `tests/eval` and none on a plain `pytest`, `-m db`, `-m "not e2e"`.
- Also `--setup-plan` on each of the two files alone (`uv run --group eval pytest tests/eval/test_eval_answer.py --setup-plan`), output recorded.
- Execute: with R4, in the real run.

### R4 — Record a full run (M)
- Add `tests/utils/eval/score_sheet.py`: `ScoreSheet` takes the search result and the answer result, each handed over only after that test's
  assertions; `entry()` is None until it has both with all three means. Reads the commit with `git rev-parse` and `git status --porcelain`.
- `-dirty` comes from `git status --porcelain -- :/api/app :/api/tests :/api/pyproject.toml` (root-anchored: the eval runs from `api/`), so
  untracked files elsewhere do not count.
- `.claude/rules/testing.md` rule 6 and `.claude/rules/testing-python.md` rule 7: add the exception above. Signing this plan approves those two lines.
- A session fixture in `tests/eval/conftest.py` appends at teardown and prints the mean score, or prints why nothing was written.
  `EVAL_NEW_BASELINE` is read there into `new_baseline_reason`.
- Test: `tests/unit/test_score_sheet.py` (both, one only, a None mean, the reason, the dirty suffix with a fake git runner, a change outside the three paths).
- Execute: `uv run --group eval pytest tests/eval/test_eval_search.py` (about 9 min) writes nothing; then
  `uv run --group eval pytest tests/eval` (about 1 hour) appends one entry; then the unit test on the result.
  Also, with one uncommitted change under `api/app`, call the real git reader from `api/` and show `<sha>-dirty`; restore the change.

### R5 — Docs (S)
- ADR-131 (history, allowed drops, previous-entry comparison; replaces ADR-130's "both tests share one module"; ADR-129 holds: the eval tests
  themselves set no floor), `EVALUATION.md`, `RUNBOOK.md`, `ARCHITECTURE.md` section 7 and repo layout, `DOMAIN_GLOSSARY.md`
  (score history, mean score, new baseline), the spec ticked, `verification.md`.
- `.claude/rules/api-project-structure.md`, `eval/` row: add the score history. Signing this plan approves that one line.

## Delivery
One draft PR for the ticket (A4).

## Contract changes
New persisted format `api/eval/scores.json`. No API, database, schema of the app or setting changes. A full eval run now modifies a tracked file.

## Risks
| Risk | Cheapest way to remove it |
|------|---------------------------|
| session-scoped fixtures clash with `asyncio_default_fixture_loop_scope = "function"` | they are sync with `asyncio.run`, as today; `--setup-plan` and the single-file run of R4 first |
| an honest rerun fails on judge noise beyond 0.02 | only two runs measured (0.0112 apart); the real run of R4 is a third point, reported in `verification.md` |
| the seed's dataset digest or settings differ from what a run writes, so the first real run is "not comparable" | compare them field by field in R4. A seed field changes only when shown to be a copy error against the sources in R1; a real difference is a new baseline (`EVAL_NEW_BASELINE`), never a seed edit |
| a worse run fails CI only if its entry is committed | accepted: the RUNBOOK says to commit `scores.json` with any change that can move a score |

## Not covered
Running the eval in CI; noticing a change for which nobody made a run.
