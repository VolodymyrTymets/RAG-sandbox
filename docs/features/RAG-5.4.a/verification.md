# RAG-5.4.a — verification (2026-12-16)

## Static checks and unit tests
`ruff check .`, `ruff format --check .`, `mypy` (also with `--group eval`): clean. Full `uv run pytest` with Docker up: `1599 passed in 149s`.

## Split (AC1)
- `pytest tests/eval --collect-only`: 9 tests (answer, search, 7 Ragas). Plain, `-m db` and `-m "not e2e"` runs collect no eval test.
- `--setup-plan` of each module alone resolves its fixtures (session-scoped; `chat_host_ready` module-scoped).
- The full run below ingested the 193 files once.

## The check fails on a worse run (AC5)
A third, deliberately worse entry added by hand: `test_committed_scores` failed, naming 3 items, among them
`recall_at_5: 0.8000 -> 0.7750, allowed drop 0.0`. After `git checkout -- api/eval/scores.json`: 13 passed.
AC6 and AC7 are covered by `test_score_regression.py`, `test_score_history_file.py` and `test_committed_scores.py`.

## Dirty commit
`current_commit()` with uncommitted code gave `b07ecec-dirty`; after the commit, `32813f5`.

## Real runs (AC4), commit `32813f5`
- `pytest tests/eval/test_eval_search.py`: `1 passed in 501.56s`; printed
  `scores: nothing written to eval/scores.json, the answer test did not run or did not pass`;
  `git status --short api` afterwards was empty.
- `pytest tests/eval`: `9 passed in 3968.58s (1:06:08)`; printed
  `scores: mean score 0.7339, added to eval/scores.json`. One entry was appended.
- `pytest tests/unit/test_committed_scores.py` on the result: `1 passed`.

## The new entry against the runs before
Settings, dataset digest, judged (37) and refused (3) are identical in all three entries.

| Score | seed 1 | seed 2 | this run |
|-------|--------|--------|----------|
| recall@5 / MRR@5 / precision@5 | 0.8 / 0.6875 / 0.16 | same | same |
| faithfulness | 0.9340 | 0.9228 | 0.9091 |
| answer relevancy | 0.9842 | 0.9831 | 0.9834 |
| context precision | 0.8636 | 0.8636 | 0.8636 |
| mean | 0.7382 | 0.7362 | 0.7339 |

The check passed (faithfulness -0.0137 of 0.02 allowed, mean -0.0023 of 0.01). Faithfulness spans 0.0249 over the three
runs, more than the drop allowed then.

## After the self-review fixes
Fixed: the Ragas version and the dataset digest are read before the ingestion, a run with a failed test writes nothing, and
the `-dirty` check also covers `api/migrations` and `api/uv.lock`. `ruff`, `ruff format --check`, `mypy`: clean; unit tests
`1232 passed, 369 deselected`; `--setup-plan` shows `score_sheet` set up before `ingested_settings`;
`pytest tests/eval/test_eval_search.py`: `1 passed in 503.16s`, nothing written.

## Allowed drop raised
After the runs above the maintainer raised the answer allowance from 0.02 to 0.03. The numbers in this file were judged under 0.02
and passed it, so they pass 0.03 too.

## Not verified
- The full eval run after the self-review fixes (the entry in `scores.json` comes from `32813f5`, before them).
- `test_eval_answer.py` run alone for real (only `--setup-plan`).
- A real eval run with a failed test, or with `EVAL_NEW_BASELINE` (unit tests only).
- The check in CI before the PR is opened.
