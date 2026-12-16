# RAG-5.4.a — split the eval tests, keep the scores, fail on a worse run

## Problem
The six scores of an eval run live in the terminal and in a table of `docs/EVALUATION.md` typed by hand. Nothing notices that a
change made them worse. Both kinds of score sit in one test module.

## Scope
Task 5.4.a of the scope breakdown: two eval test modules, a committed score history, a mean score, and a check that the newest run is
not worse than the one before.

## Decided with the user (2026-12-16)
- Allowed drop: 0 for recall@5, MRR@5, precision@5; 0.03 for faithfulness, answer relevancy, context precision; 0.01 for the mean score. (The signed plan says 0.02 for the answer
  scores; raised to 0.03 after the third run showed the noise.)
- The newest entry is compared with the entry just before it.
- Mean score: the plain average of the six values (precision@5 as it is, although it tops out near 0.2).
- A full, passing eval run may write `api/eval/scores.json`: an exception to `testing.md` rule 6 and `testing-python.md` rule 7, for that file only.

## Acceptance criteria
- [x] AC1 `tests/eval/test_eval_search.py` and `test_eval_answer.py` replace `test_eval_retrieval.py`; a run of both ingests the corpus once, and each file runs on its own.
- [x] AC2 `api/eval/scores.json` is committed, oldest entry first. An entry holds: date and time, commit, settings, dataset digest, the six scores, the mean score, judged and refused counts, and an optional new-baseline reason.
- [x] AC3 It is seeded with the two runs of RAG-5.4.
- [x] AC4 A run in which both eval tests pass appends one entry and prints the mean score. A failed, partial or single-file run appends nothing and says so.
- [x] AC5 A unit test (CI, no Ollama, no Docker) fails when the newest entry is worse than the one before: any metric or the mean beyond its allowed drop, or more refused answers. The message names each value, before, after and the allowed drop.
- [x] AC6 Entries with other settings or another dataset are not comparable: the test fails unless the newer one carries a new-baseline reason (`EVAL_NEW_BASELINE="why"` on the run). An entry with a reason is not compared.
- [x] AC7 A file that is missing, not valid, has fewer than two entries, or whose mean is not the average of its six scores fails, never passes.

## Edge cases
| Case | Expected |
|------|----------|
| a drop exactly equal to the allowed one | passes |
| a better run | passes |
| a mark the judge could not give for a whole metric (mean is None) | no entry is written; the run says why (AC4) |
| uncommitted changes under `api/app`, `api/tests` or `api/pyproject.toml` | the commit is recorded with `-dirty` |
| the write fails | the run errors; the old file is intact (temporary file, then rename) |

## Out of scope
A score floor, comparing with a fixed baseline (5.6), p95 latency (5.5), running the eval in CI, changing any metric, the chat, the
dataset or a setting, charts of the history.

## Assumptions
- More refused answers fails the check: refused cases are left out of the means, so refusing more could raise them.
- `EVALUATION.md` keeps its log for reading; `scores.json` is what the check reads.
