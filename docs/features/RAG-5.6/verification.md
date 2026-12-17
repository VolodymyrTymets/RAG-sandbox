# RAG-5.6 — verification

## R1 — three full eval runs (2026-12-17; in commit `cfbb598` with R2)
Command, three times in a row, each alone: `uv --directory api run --group eval pytest tests/eval -q --junitxml=<file>`.
Commit `771bec9` (clean `api/`), Python 3.14.6, `CHUNK_*`, `RETRIEVAL_*`, `OLLAMA_*_MODEL` not set in the shell. Settings of the entries equal the defaults of
`app/config.py` (1000/200, top_k 5, max_distance 0.55, `bge-m3`, `qwen3:8b`, Ragas 0.4.4); `api/.env` could not be read here, the entries show it sets none of them.

| Run | recorded_at (UTC) | Time | recall@5 | MRR@5 | precision@5 | faithfulness | answer relevancy | context precision | mean | judged / refused |
|-----|-------------------|------|----------|-------|-------------|--------------|------------------|-------------------|------|------------------|
| 1 | 11:12:16 | 58m41s | 0.8000 | 0.6875 | 0.1600 | 0.9541 | 0.9855 | 0.8636 | 0.7418 | 37 / 3 |
| 2 | 12:54:34 | 1h42m04s | 0.8000 | 0.6875 | 0.1600 | 0.9097 | 0.9847 | 0.8461 | 0.7313 | 38 / 2 |
| 3 | 14:04:16 | 1h02m49s | 0.8000 | 0.6875 | 0.1600 | 0.9055 | 0.9796 | 0.8636 | 0.7327 | 37 / 3 |
| mean | | | 0.8000 | 0.6875 | 0.1600 | 0.9231 | 0.9833 | 0.8578 | 0.7353 | |
| spread (max - min) | | | 0 | 0 | 0 | 0.0486 | 0.0059 | 0.0175 | 0.0105 | |

Run 2 is the one that changed the plan: it refused 2 answers (not 3) and its faithfulness was 0.0444 below run 1, so `test_committed_scores.py` failed
(`faithfulness: 0.9541 -> 0.9097, allowed drop 0.03`, mean and refused rules too). R1 stopped; the maintainer decided on 2026-12-17: continue with
run 3, answer allowance 0.03 -> 0.05. `scores.json` was not edited. Run 2's time (1h42m) is slower than runs 1 and 3 (the machine was busy); it is not used.

Checks after run 3: search scores equal in all three; faithfulness spread 0.0486 (limit 0.05); runs 5, 5-repeat and 6 are within 0.05 below the new means on
every metric (closest: faithfulness 0.9091 against 0.9231).
`test_committed_scores.py` fails on the committed history until R3 changes the allowances: expected, see the plan.

## R2 — run 0 schema, file, builder and command (commit `cfbb598`)
`uv --directory api run --group eval python -m app.cli --freeze-baseline` on the committed history:
```
run 0 written to .../api/eval/baseline.json: mean score 0.7353 from 3 runs on 771bec9      (exit 0)
.../api/eval/baseline.json exists: pass --force to replace it                              (second call, exit 1)
```
The file after the second call is byte-identical to the one after the first (`cmp`). The means equal the ones computed by hand from the three entries
(faithfulness 0.9231, answer relevancy 0.9833, context precision 0.8578, mean 0.7353) and the spread equals their min and max.
Tests: `test_baseline_builder.py`, `test_baseline_schema.py`, `test_baseline_file.py`, `test_cli_freeze_baseline.py`: 29 passed.
One failing run on the way, fixed in the test (not the code): `test_a_score_outside_its_spread_is_refused` changed a score without the mean, so the mean rule
refused first; the test now keeps the mean right.
Gates: `ruff check .` all passed, `ruff format --check .` 298 files formatted, `mypy` no issues in 294 files, unit suite 1289 passed, 1 failed:
`test_committed_scores.py` (run 3 refused 3 after run 2 refused 2: the old rule), the failure R3 resolves.

## R3 — allowances and the floor (commit `c883980`)
`ALLOWED_DROPS`: answer scores 0.03 to 0.05, mean 0.01 to 0.025 (maintainer, 2026-12-17). `refused_ceiling`, `below_baseline` added.
Executed on a temporary copy of the committed files (`scores.json` untouched, `git diff --exit-code` empty):
```
real entries below run 0: none
worse copy (faithfulness 0.87, recall_at_5 0.775, refused 4):
   recall_at_5: 0.8000 -> 0.7750, allowed drop 0.0
   faithfulness: 0.9231 -> 0.8700, allowed drop 0.05
   refused answers: 3 -> 4, allowed rise 0
newest vs previous (refused 2 -> 3, ceiling 3): no problem
```
Gates: ruff, format, mypy clean; unit suite 1304 passed. The mean's limit equals the sum of the three answer limits over six (3 x 0.05 / 6), so it can
no longer fail alone; a test shows it and ADR-133 says it.

## R4 — freeze checks (commit `3420e24`)
`test_baseline_frozen.py`: 8 passed (the dataset digest, six defaults, and the field names on both sides). With the default of `chunk_size` patched in memory
to 500 the same test function fails: `the default of CHUNK_SIZE is not 1000, the value of run 0: run 0 is frozen: a change is a new baseline, in its own PR with
an ADR; run the eval with EVAL_NEW_BASELINE="why" and see docs/RUNBOOK.md`. Unit suite 1312 passed.

## R5 — docs
ADR-133 (new); ADR-131 and ADR-128 amended; `EVALUATION.md` (run 0 section, log row 0, answer-score rows, limits), `DOMAIN_GLOSSARY.md` (run 0, spread, floor),
`ARCHITECTURE.md` (layout, section 7), `RUNBOOK.md` (run 0 paragraph), `.claude/rules/api-project-structure.md` and `testing-python.md` rule 20 (one line each).

## Self-review (`/review-pr`, code-reviewer on `git diff main...HEAD`): 1 blocking, 3 should-fix, 3 nits, all fixed
- **Blocking, reproduced first:** the floor decided the series by equal settings only, so a run after a `EVAL_NEW_BASELINE` marker with run 0's recorded
  settings (hybrid search changes code, not settings) was held to run 0 for good: `below_baseline` returned `mrr_at_5`, `faithfulness`, ... for it. Fixed:
  a series is a place in the history (`ScoreRegression.baseline_series`, `refused_ceiling` since the last marker); the committed test checks run 0's series
  only. New tests: later run after a marker not in the series, a new run 0 does not fail against the runs before its marker, no source runs means no series.
- **Should fix:** the documented procedure (three runs all marked) was refused by the builder: now only the first run may carry the mark (builder, test, RUNBOOK,
  EVALUATION, ARCHITECTURE, ADR-133); stale 0.03 / 0.01 numbers in RUNBOOK and EVALUATION replaced; `refused_ceiling([])` could make the limit stricter than
  the previous run: the limit is `max(previous, ceiling)` (test added).
- **Nits:** "cannot fail on the mean alone" now says "apart from rounding" (code, ADR, test name); tests for `--freeze-baseline` with `--out`, `--seed`,
  `--check`; one test renamed to what it checks.
- After the fixes: `ruff check .`, `ruff format --check .`, `mypy` clean (295 files); unit suite 1321 passed; plain `pytest` **1690 passed in 111.77s**.

## Final gates (after R5, tree as committed)
`uv --directory api run --group eval pytest -q` (plain, no `-m`; the eval level is not collected): 1681 passed in 95.86s before the review fixes; **1690 passed in 111.77s** after them.
`ruff check .`, `ruff format --check .`, `mypy`: clean (see R2 to R4). `--group eval` is used so the venv keeps Ragas while the checks run.

## Not verified
- `api/.env` could not be read here; its absence of overrides is shown only by the recorded settings of the three entries.
- p95 latency: out of scope (ADR-133).
- The floor was not exercised by a fourth full run; it was run on the six committed entries and on a made-up worse copy.
