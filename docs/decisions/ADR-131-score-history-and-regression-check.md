# ADR-131 — The scores of each full eval run are kept in a file, and a unit test fails on a worse run

- **Date:** 2026-12-16
- **Status:** accepted; amended by ADR-133 (answer scores may drop 0.05, the mean 0.025, and the refused rule compares with the series' highest count)
- **Deciders:** maintainer (allowed drops, comparison with the previous run, plain average, the write exception)
- **Ticket:** RAG-5.4.a

## Context
The six scores (ADR-128, ADR-130) were printed to the terminal and typed by hand into a table. Nothing noticed that a change made them worse. The eval takes an hour and needs local models, so CI does not run it.

## Decision
- **History:** `api/eval/scores.json`, committed, oldest entry first: time, commit, settings, dataset digest, the six scores, their mean, judged and refused counts. Seeded with the two runs of RAG-5.4 (their time of day was not recorded, so it reads 00:00 UTC).
- **Writing it:** a run in which both eval tests pass appends one entry at the end of the session. A failed or single-module run appends nothing and says so. This is the one exception to `testing.md` rule 6 and `testing-python.md` rule 7 (a test writes nothing into the repository), and it includes the two tests handing their reports to one session object. A write that fails errors the run and keeps the old file.
- **Mean score:** the plain average of recall@5, MRR@5, precision@5, faithfulness, answer relevancy and context precision.
- **The check:** `tests/unit/test_committed_scores.py` compares the newest entry with the one before it, so CI sees a committed worse run. Allowed drop: 0 for the three search scores, 0.03 for the three answer scores, 0.01 for the mean; more refused answers fails too, because refused cases are left out of the means.
- **Comparable only:** other settings or another dataset fail the check unless the newer entry has a `new_baseline_reason` (`EVAL_NEW_BASELINE="why"` on the run). That entry is not compared and starts a new series.
- **Two eval modules** (`test_eval_search.py`, `test_eval_answer.py`) with session-scoped setup in `tests/eval/conftest.py`: the corpus is still ingested once. This replaces ADR-130's "both eval tests share one module".
- The eval tests themselves still set no floor (ADR-129).

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| No allowed drop | two runs of the same code were 0.0112 apart on faithfulness |
| Comparing with a fixed baseline | run 0 does not exist yet (5.6); revisit then |
| The run writes elsewhere and a command appends | a forgotten step loses the run; the maintainer chose the exception |
| Scaling precision@5 by 5 in the mean | the maintainer chose the plain average |

## Consequences
- A worse run is caught only if its entry is committed, and a change nobody ran the eval for is not noticed.
- Small drops within the allowance can add up over several runs, because each is compared with the one before only.
- Precision@5 tops out near 0.2, so it pulls the mean down and moves it little.
- A full eval run modifies a tracked file.
- Only the newest pair is compared: running again after a red check compares the new run with the worse one, and it passes. Throw a bad run away (`git checkout -- api/eval/scores.json`) instead.
- The number of answers behind each mean is not stored, so more unmarked answers can raise a mean unnoticed.
- Whether a run failed is read when the session fixtures end, so an error in the very last test's own teardown does not stop the entry.
- The answer allowance was first 0.02. A third run of unchanged search and answers read faithfulness 0.9091, 0.0249 below the first run, so the maintainer raised it to 0.03 (2026-12-16). Noise beyond that can still fail an honest rerun.

## Revisit when
Done in ADR-133 (run 0, and an unchanged rerun failed on noise). Revisit if an honest rerun falls outside the allowances again.
