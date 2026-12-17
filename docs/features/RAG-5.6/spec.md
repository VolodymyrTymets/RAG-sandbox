# RAG-5.6 — Run the baseline and freeze its settings

## Problem
Runs 1 to 6 and the three entries of `api/eval/scores.json` were measured while the system was still changing. No run is called the baseline, so
nothing says what a Phase 6 technique (hybrid search, reranker, ...) is compared with, and a silent change of dataset or settings is caught only
against the previous entry (ADR-131). The retrieval has no floor (ADR-128) and the answer scores' noise is known from three runs only (0.025).

## Goal / business value
Goal 2 (measured search quality: every technique is compared with the baseline), under P2 (runs stay comparable; nothing frozen changes silently).
Goal 1: the spread of run 0 is shown, so the reader sees how big a difference must be before it means something.

## Scope
- in: three fresh full eval runs on the current code; **run 0** = their mean per metric, kept in a committed file with its settings, dataset digest,
  source runs and observed spread; a unit test that fails when the golden dataset or the app's frozen settings differ from run 0; a floor: a later
  entry with the same settings and dataset must not fall below run 0 by more than the allowed drop (answer scores 0.05, decided 2026-12-17 after run 2 of this ticket moved faithfulness by 0.0444 on identical code); the results log of `EVALUATION.md`; an ADR.
- **out (explicit):** p95 latency for run 0 (stays "not a baseline", EVALUATION.md); changing any metric, the dataset, the chat, retrieval,
  chunking or the prompt; running the eval in CI (T4); a second judge model (P4); diagnosing the 8 missed questions; a floor for latency or refusals.

## Acceptance criteria
- [x] AC1 Given a clean checkout, when the eval is run three times, then `scores.json` has three new entries on the same commit with equal settings.
- [x] AC2 Given those entries, then `api/eval/baseline.json` holds run 0: the mean of each of the six scores (4 decimals), the mean score, the settings,
      the dataset digest, the commits of the three runs and the min and max of each score.
- [x] AC3 Given a changed `golden_dataset.json`, `CHUNK_SIZE`, `CHUNK_OVERLAP`, `RETRIEVAL_TOP_K`, `RETRIEVAL_MAX_DISTANCE`, or a model default in
      `app/config.py`, when the unit tests run, then one fails and names the setting.
- [x] AC4 Given the newest entry has run 0's settings and dataset and a score below run 0 by more than allowed, then the unit test fails and names
      the metric; an entry with `new_baseline_reason` or other settings is exempt.
- [x] AC5 Given the real files, the floor test passes for the three new entries and for the existing ones that share run 0's settings.
- [x] AC6 `EVALUATION.md` has the run 0 row (commit, counts, scores, spread, time) and says what is frozen; glossary, ARCHITECTURE section 7 and
      the RUNBOOK say how to change run 0 (a PR of its own with an ADR).

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| spread of the three runs larger than the allowed drop (0.05) | stop and report; the floor is not chosen silently (B4, F2) | plan |
| a run has a different refused count (2 or 3 seen) | allowed: the answers are sampled. The run-to-run check no longer fails on a lower count; a rise over run 0's highest count still does. The history is append-only and never edited (P2); the builder takes three entries of one clean commit | maintainer 2026-12-17 |
| `baseline.json` missing or its digest not the dataset's | unit test fails with the path | plan |
| a Phase 6 technique that changes settings | its entry carries `EVAL_NEW_BASELINE`, is exempt from the floor, and is compared with run 0 by hand in the log | plan |
| the search scores differ between the three runs | they are deterministic (runs 1 to 6); a difference is a bug, stop and report | plan |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Number of runs | 3, run 0 = mean (maintainer, 2026-12-17) | answered |
| 2 | Floor in this ticket | yes, small (maintainer, 2026-12-17) | answered |
| 3 | p95 latency | not in run 0 (maintainer, 2026-12-17) | answered |
| 4 | Floor size for answer scores | 0.05 below run 0 (maintainer, 2026-12-17: raised from 0.03, run 2 moved faithfulness 0.0444); search scores 0 | answered |
| 6 | Allowed drop of the mean score | 0.025 (= 0.05 on three of six metrics, half), was 0.01; run 2 moved the mean 0.0105 | **yes**: not stated by the maintainer |
| 5 | Run 0 stored in its own file, not in `scores.json` | yes: `scores.json` is append-only history, run 0 is one fixed record; a flag inside it could be moved by a later append | no |
