# RAG-5.6 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr · 2026-12-17

Spec: `spec.md`. Branch: `feat/RAG-5.6-baseline-run-0` from `main` (771bec9).

Pattern followed: RAG-5.4.a score history (`app/schemas/eval/score_history.py`, `app/services/eval/score_history_file.py`,
`score_regression.py`, `tests/unit/test_committed_scores.py`): a strict Pydantic schema, a file class with an atomic write, a pure comparison class,
a unit test on the committed file. No new dependency, no new pattern, so the ADR records a decision, not a pattern (D1).

## Contract changes
- boundary: none (API, `openapi.json`, SSE, settings unchanged).
- data: new committed file `api/eval/baseline.json` (run 0). `scores.json` gets three appended entries, format unchanged. Rollback: revert the PR.
- generated output: none. `uv.lock` untouched.

## Requirements (ordered, one commit each; paths relative to `api/`)

### R1 — Three full eval runs (L, about 3 hours of machine time, no code)
- files: `eval/scores.json` (three entries appended by the runs themselves, ADR-131)
- layer: eval level, no code change; made on a clean tree so each entry's commit has no `-dirty`
- precondition: Docker, Ollama with `bge-m3` and `qwen3:8b`, corpus folder; nothing else heavy running (P4); the Langfuse `tracing` profile stopped;
  `CHUNK_*`, `RETRIEVAL_*` and `OLLAMA_*_MODEL` not set in the shell or in `api/.env`; the first entry's `settings` is compared with the defaults of
  `app/config.py` before the second run, and a difference stops the work (else R4 would fail after 3 hours)
- test: none new. The runs' own tests pass (setup checks of ADR-129).
- executed how: `uv --directory api run --group eval pytest tests/eval -q` three times in a row, each with `--junitxml`; the entries, the
  durations and the refused cases go into `verification.md`. Then `pytest tests/unit/test_committed_scores.py` (each against the previous).
- stop rule, checked after every run: search scores differ from the run before, or a run's own tests fail: stop and report. (Changed 2026-12-17 after
  run 2: it refused 2 answers, not 3, and moved faithfulness 0.0444; the refused count and the 0.03 allowance were wrong assumptions, see R3.) Never hand-edit or delete from `scores.json` (P2). After the third run, before any code: the answer-score spread above 0.05, or an existing
  entry (runs 5, 5-repeat, 6) more than an allowed drop below the new means, so AC5 could not hold: stop and report (B4).
- risk: an hour-long run can fail late (Ollama swap): a failed run writes nothing. A run whose tests pass is always written, however many answers it
  refused, so a bad one stays in the history: that is why the checks above run after each run, not after the third.

### R2 — Run 0 schema, file, builder and command (M)
- files: `app/schemas/eval/baseline.py` (new: `Baseline` = `settings`, `dataset_sha256`, `scores`, `mean_score`, `source_commits`, `answers_judged`,
  `answers_refused`, `spread: dict[str, tuple[float, float]]`, `frozen_at`; strict like `ScoreEntry`),
  `app/services/eval/baseline_file.py` (new: `BaselineFile.load/write`, `BaselineError`, path `eval/baseline.json`),
  `app/services/eval/baseline_builder.py` (new: `BaselineBuilder.from_entries(entries)`: refuses fewer than three entries, entries with other
  settings, other dataset, a `new_baseline_reason`, not one shared commit, or a `-dirty` commit (so an old run can never slip in); mean per metric rounded to 4 decimals, mean score from the six means), `app/cli/__init__.py` (change: allow `--force` and `--out`-style checks with `--freeze-baseline`, help text), `app/cli/freeze_baseline.py` (new, registered as `--freeze-baseline` like `--draft-golden-dataset`:
  takes the last three entries, refuses to overwrite an existing file without `--force`, ADR-127 wording), `eval/baseline.json` (new, written by it)
- layer: `schemas/eval/`, `services/eval/` and `cli/`, as 5.4.a and 5.1
- test: one file per module, as 5.4.a: `test_baseline_schema.py`, `test_baseline_file.py`, `test_baseline_builder.py`, `test_cli_freeze_baseline.py`
  (incl. `--freeze-baseline --force` passes the parser) — mean and spread on made-up entries, each refusal (including two commits and `-dirty`), round trip, missing and invalid file, wrong mean, the
  command refuses to overwrite without `--force` (on `tmp_path`)
- executed how: `uv --directory api run python -m app.cli --freeze-baseline`; show the file, that it re-loads, and that a second call without
  `--force` exits non-zero and leaves it unchanged; the numbers are copied to `verification.md` beside the three entries
- risk: none

### R3 — The allowances and the floor (M)
- files: `app/services/eval/score_regression.py` (change first: `ALLOWED_DROPS` answer scores 0.03 -> 0.05 and `mean_score` 0.01 -> 0.025 (assumed, Q6);
  the run-to-run refused rule becomes: fail only when refused rises above the highest count among the earlier entries of the same series, so 3 -> 2 -> 3
  passes; the floor uses the same constants and the same refused rule against run 0), `tests/unit/test_score_regression.py` (update the 0.03/0.01 and
  refused cases, add 3 -> 2 -> 3), `docs/decisions/ADR-131` (one-line pointer to ADR-133: the allowances changed). Then the floor:
- files: `app/services/eval/score_regression.py` (change: add `ScoreRegression.below_baseline(baseline, entry) -> list[str]`; reuse `ALLOWED_DROPS`
  and the comparability rules; an entry with a reason or other settings returns `[]`), `tests/unit/test_committed_scores.py` (change: add the
  floor test over every entry that shares run 0's settings), `tests/unit/test_score_regression.py` (change: floor cases)
- layer: `services/eval/`
- test: each metric at the exact limit (float slack as in 5.4.a), above, below; exempt entry; a refused-count rise over run 0
- executed how: write a history with a deliberately worse copy of the last entry to a temporary file (`ScoreHistoryFile.load` takes a path) and show
  the floor check failing there and naming the metric; the committed `scores.json` is never touched; then the real-file test passing
- risk: the floor makes an honest rerun fail on noise; see Risks

### R4 — Freeze checks (S)
- files: `tests/unit/test_baseline_frozen.py` (new): the sha256 of `eval/golden_dataset.json` equals `baseline.dataset_sha256`; the **defaults written in
  `app/config.py`** (`Settings.model_fields[name].default` for `chunk_size`, `chunk_overlap`, `retrieval_top_k`, `retrieval_max_distance`,
  `ollama_llm_model`, `ollama_emb_model`; `Settings` is not built, so no environment variable can change the result) equal run 0's; the message
  names the setting and says "a change is a new baseline: its own PR, an ADR, `EVAL_NEW_BASELINE`"
- layer: tests
- executed how: run it green; then change `CHUNK_SIZE` default in a scratch copy of the check (monkeypatch in the test, not the code) and show the failure
- risk: none

### R5 — Docs and ADR (S)
- files: `docs/decisions/ADR-133-run-0-baseline-and-floor.md` (decision: 3 runs, mean, spread, separate file, floor sizes, what is frozen, how to
  change it; revisit when), `docs/EVALUATION.md` (run 0 row, "what is frozen", remove "no frozen baseline exists yet" and "no floor until 5.6" lines,
  limits), `docs/DOMAIN_GLOSSARY.md` (Baseline / run 0 no longer "planned"; floor; spread), `docs/ARCHITECTURE.md` (section 7, repo layout `api/eval/`),
  `docs/RUNBOOK.md` ("Scoring" paragraph: how to change run 0), `.claude/rules/api-project-structure.md` (`eval/` row, one line), `.claude/rules/testing-python.md` rule 20
  (drop "until the baseline exists (5.6)": the eval tests still set no floor, the unit tests do),
  `docs/decisions/ADR-131` ("Revisit when" answered, one line), `docs/features/RAG-5.6/verification.md`, spec ticked
- test: n/a (docs). Executed how: `ruff`, `mypy`, the unit suite; `grep -rn "5\.6" docs` shows no stale "planned" wording
- risk: signing this plan approves the two one-line edits under `.claude/rules/` (`api-project-structure.md`, `testing-python.md`)
  and a one-line pointer to ADR-133 in ADR-128 (its "5.6 adds a floor" lines)

## Docs to update in this PR
- [ ] docs/features/RAG-5.6/spec.md (acceptance criteria checked off), `verification.md` (the three runs, the build, the failing-then-passing checks)
- [ ] docs/ARCHITECTURE.md, docs/DOMAIN_GLOSSARY.md, docs/EVALUATION.md, docs/RUNBOOK.md (names `--freeze-baseline` as the way to change run 0)
- [ ] docs/decisions/ADR-133 (a settled decision: what run 0 is and what fails against it)

## Gates after each requirement (B1)
`uv --directory api run ruff check .`, `ruff format --check .`, `mypy`, `pytest -m "not db and not redis"`. The generated `openapi.json` is not touched.

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| Answer noise exceeds 0.05 across the three runs, or run 0 sits so high that runs 5 to 6 fall under it | baseline cannot be frozen as planned | R1 stop rules; the spread and the old entries are checked before any code (B4) |
| The floor fails honest reruns or Phase 6 changes that touch only code (hybrid search keeps the same recorded settings) | blocks a good technique | a technique that changes behaviour records `EVAL_NEW_BASELINE`; ADR-133 says so; R3 test covers the exempt entry. Open for a human: is an exempt entry compared with run 0 by hand only? (assumed yes) |
| Three hours of eval on a 16 GB machine swap or fail late | lost time | run one at a time with nothing else heavy; only complete runs write |

## Assumptions
- Run 0 is a fresh measurement on `main` at 771bec9 (5.5 changed only tracing, which the eval does not use); runs 5, 5-repeat and 6 stay in the history, not in run 0.
- The search scores are deterministic, so their allowed drop is 0; the answer scores 0.05 and the mean 0.025 (R3). Runs 1 and 2 of this ticket are
  the evidence: faithfulness 0.9541 and 0.9097, mean 0.7418 and 0.7313, refused 3 and 2.
- Run 0 is frozen by a unit test and by review, not by file permissions; changing `baseline.json` is a PR of its own with an ADR (ADR-127 wording).
- Estimate: R1 L (machine time), R2 M, R3 M, R4 S, R5 S.

## Not covered
p95 latency, running the eval in CI, a floor on refusals of not-answerable questions (P3, own ticket), diagnosing the 8 missed questions.
