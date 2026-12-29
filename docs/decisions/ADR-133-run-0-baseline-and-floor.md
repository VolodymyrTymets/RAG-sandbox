# ADR-133 — Run 0 is the mean of three full runs, kept in its own file, and a later run must not fall below it

- **Date:** 2026-12-17
- **Status:** accepted; amends ADR-131 (the allowed drops and the refused rule), completes ADR-127, ADR-128 and ADR-129 ("5.6 adds a floor")
- **Deciders:** maintainer (three runs and their mean, a floor in this ticket, no latency in run 0, answer allowance 0.05, mean allowance 0.025)
- **Ticket:** RAG-5.6

## Context
Every technique of Phase 6 is compared with a baseline (goal 2, P2), and no run was called the baseline. The answer scores are sampled and judged by the same 8B model that wrote them, so one run is not a number to compare with. Three runs of identical code on 771bec9 gave faithfulness 0.9541, 0.9097 and 0.9055 (0.0486 apart), the mean score 0.7418, 0.7313 and 0.7327, and 3, 2 and 3 refused answers: the chat refused q017 in two runs and answered it in the third. The search scores were identical in all three, and so were the eight questions it missed.

## Decision
- **Run 0:** the mean of each of the six scores over three full runs made on one clean commit with equal settings and dataset, four decimals; the mean score is the average of those six means. Run 0 also keeps the lowest and the highest of each score (the spread), the fewest answers judged, the most answers refused, and the three source runs.
- **Its own file,** `api/eval/baseline.json`, written by `python -m app.cli --freeze-baseline` from the last three entries of `scores.json`, and not replaced without `--force`. `scores.json` stays an append-only history; a flag inside it could be moved by a later append. The builder refuses fewer than three runs, other settings or dataset, runs on different commits, a `-dirty` commit, and a new-baseline mark on the second or third run (only the first may carry it: it starts the series the other two follow).
- **What is frozen, and how it is enforced** (`tests/unit/test_baseline_frozen.py`, which runs in CI): the sha256 of `golden_dataset.json`, and the defaults in `app/config.py` of `CHUNK_SIZE`, `CHUNK_OVERLAP`, `RETRIEVAL_TOP_K`, `RETRIEVAL_MAX_DISTANCE`, `OLLAMA_LLM_MODEL` and `OLLAMA_EMB_MODEL`. The test reads the field defaults, not a built `Settings`, so no environment variable hides a change. The metric definitions are frozen by review (ADR-128, ADR-130), not by a test. The prompt was too, until RAG-7.5: ADR-154 freezes its wording by a test and records a changed prompt in the run's settings.
- **The floor** (`ScoreRegression.below_baseline`, `test_committed_scores.py`): a committed run of run 0's series must not fall below run 0 by more than the allowed drop, and must not refuse more than the most any source run did. A **series is a place in the history**: an entry with a new-baseline reason starts one (`EVAL_NEW_BASELINE`), and every later run belongs to it, even when its recorded settings equal run 0's. That is how a technique that changes code and no recorded setting (hybrid search, a reranker; a reworded prompt too, before ADR-154 recorded it) is kept out of the floor: it is marked once. A run of another series is not failed by run 0; it is compared with it by hand, in the log. Code review of RAG-5.6 found that deciding by settings alone made the second run after a marker fail for good.
- **Allowed drops:** 0 for the three search scores (deterministic), **0.05** for the three answer scores (was 0.03), **0.025** for the mean score (was 0.01). The mean's limit is what the three answer limits add up to over six metrics (3 x 0.05 / 6), so, apart from rounding of the stored means, a run cannot fail on the mean alone; it stays as the one-number summary.
- **The refused rule of ADR-131 changes:** a run fails only when it refused more answers than the most any earlier run since the last new-baseline entry did (3, 2, 3 passes), not more than the run before, and never fewer than the run before.
- **No latency in run 0:** the eval is not traced, and a p95 needs the tracing stack and hand-asked questions on a stated machine state (ADR-132). `docs/EVALUATION.md` keeps saying it is not a baseline.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| One run as run 0 | the spread is unknown and 0.045 on faithfulness was seen on unchanged code |
| Reuse runs 5, 5-repeat and 6 | they predate the tracing change and are on three commits; the ticket says to run the baseline |
| Five runs and the median | about four more hours for a spread the three already show |
| Run 0 as a flag inside `scores.json` | a later append or hand edit could move it silently (P2) |
| Keep 0.03 and ask for a rerun when a run is outside it | the history is append-only: a bad run cannot be removed, and honest runs went outside it |
| A floor of the lowest source run | it would let every score drift down to the worst run seen |

## Consequences
- Run 0 is a sample of three: a difference smaller than the spread (faithfulness 0.9055 to 0.9541, answer relevancy 0.9796 to 0.9855, context precision 0.8461 to 0.8636) is not evidence for a technique.
- With 0.05 an answer score can fall by 0.05 below run 0 and still pass; small drops are caught only by reading the log.
- A judge that is the answering model can be too kind to its own text (EVALUATION.md limits); run 0 inherits that.
- `tests/unit/test_baseline_frozen.py` fails on a deliberate change of a setting until the change is its own PR with an ADR and a new `--freeze-baseline --force`; that is intended.
- The floor does not notice a run that nobody made, or a technique that changes behaviour without changing a recorded setting and is not marked `EVAL_NEW_BASELINE`.

## Revisit when
A Phase 6 technique needs run 0 recomputed (new baseline, own PR), the judge is changed (ADR-130), a latency baseline is wanted, or an honest rerun falls outside 0.05.
