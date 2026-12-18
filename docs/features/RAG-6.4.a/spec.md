# RAG-6.4.a — Evaluate query rewriting: retrieval only, on the multi-turn questions, 1 run

## Problem
Query rewriting (RAG-6.4, ADR-139) is built, switchable and off by default, but nothing says whether it helps. The golden dataset cannot say: its 46
questions all stand alone, so a rewrite has no history to use. The 12 follow-up cases of `api/eval/multi_turn_dataset.json` exist and a command
checks their sources, but no eval code reads them, so no score exists. Phase 6 keeps a technique only if it beats the previous best (scope doc).

## Goal / business value
Goal 2 (measured search quality: the technique against the baseline, one change per run) and goal 1 (the report shows each follow-up, its rewrite
and where the right chunk ranked, so the technique can be read, not only scored). All local (P1), no new model (P4).

## Scope
- in: an eval test (a module collected only when its file is named) that, on one ingested database, searches each multi-turn follow-up twice with the same retrieval settings and k = 5: as asked
  (the control) and as `QueryRewriter` rewrites it from the case's history (the technique); recall@5, MRR@5 and precision@5 of both arms with the
  ADR-128 matching rule; a report with every case's two ranks and the rewrite; one run, recorded in `docs/features/RAG-6.4.a/verification.md` and in
  the "What really works" table of `docs/EVALUATION.md` with a kept-or-dropped verdict by a rule fixed before the run; a short ADR for the method.
- **out (explicit):**
  - Answer scores (faithfulness and the others), the share of refused answers, latency: not part of a "retrieval-only run" (scope doc).
  - Any write to `api/eval/scores.json` or `baseline.json`, any `RunSettings` field, the golden dataset, the frozen defaults (P2). The multi-turn
    run is not a full run and its set is not run 0's set.
  - Turning rewriting on by default (a new baseline: its own PR with an ADR and answer scores), `ChatService`, `ChatAnswerer`, the prompt, `/search`.
  - Rewriting questions that stand alone (the golden set with a made-up history), other variants of the rewrite prompt, other history lengths: one change per run.
  - Editing the 12 cases, or setting `reviewed: true`: that is the maintainer's reading of the sheet.

## Acceptance criteria
- [ ] AC1 Given the multi-turn dataset has `reviewed: false` or its corpus digest differs from the corpus folder's, then the eval fails before any
      embedding is paid for, as the golden dataset does; it never scores an unread set.
- [ ] AC2 Given a valid set, the test searches each case's follow-up as asked (control) and as `QueryRewriter` rewrites it from the case's history
      (technique), on the same database, the same `RetrievalService` and k = 5, and the rewrite is the app's own code (`QueryRewriter.rewrite`), not a copy.
- [ ] AC3 A right chunk is the one of ADR-128 (`source_path` and the excerpt inside the chunk); recall@5, MRR@5 and precision@5 are computed for each
      arm by the code the golden scorer uses (one matching rule, not two); a unit test with fakes proves the numbers.
- [ ] AC4 A rewriter that cannot answer fails the run: no fallback to the raw question, so a score never mixes arms (ADR-139, P2).
- [ ] AC5 The report prints the header (retrieval technique, rewrite model and history turns), both arms' three scores and, for each case, the two
      ranks and the rewrite text; the question texts are public-docs follow-ups written by hand (D8 is not touched).
- [ ] AC6 `api/eval/scores.json`, `baseline.json`, `golden_dataset.json`, `multi_turn_dataset.json` and `api/openapi.json` are byte for byte unchanged by
      the code and by the run (the person's `reviewed` edit comes before, in its own commit).
- [ ] AC7 One run is made with `RETRIEVAL_MODE=hybrid`, no reranker, rewriting on (control: the same without it), and its report and settings are in
      `docs/features/RAG-6.4.a/verification.md`; `docs/EVALUATION.md` has the new row and the verdict by the rule in the plan.
- [ ] AC8 `ruff`, `format`, `mypy`, the unit suite and `pytest` pass.
- [ ] AC9 `pytest tests/eval --collect-only` lists the same tests as before (the new module is absent) and `pytest tests/eval/test_eval_multi_turn.py --collect-only` lists its one test.
- [ ] AC10 A rewriter that would do nothing (no model, `history_turns` 0) is refused by the scorer, so the technique arm can never silently equal the control.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| The rewrite equals the follow-up | both arms search the same text and score the same for that case; counted as "unchanged" in the report | assumption |
| The right chunk is in both arms at the same rank | no gain, no loss for that case | assumption |
| The set holds 12 cases | one case is 0.0833 of recall; the verdict says so and is weak evidence by size | assumption |
| The model answers differently on a second run | one run is what the scope doc asks; the report says the rewrite text, so a second run can be compared by hand | scope doc |
| The full `pytest tests/eval` is run | the new module is not collected: it runs only when its own file is named on the command line, so a full run (ADR-131: the search and the answer modules) is the same run as before and cannot lose its `scores.json` entry to it | gate of the plan |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | What is "the previous best" for a set no technique was ever run on? | the control arm of the same run: hybrid, no rewriting, same database and cases; the golden-set scores (hybrid 0.8750 recall) are another dataset and not comparable | yes, a glance |
| 2 | Which retrieval mode? | `RETRIEVAL_MODE=hybrid`, reranking off: hybrid is the previous best and the maintainer kept reranking off (2026-12-18), as in 6.3.a | no |
| 3 | When is rewriting kept? | when recall@5 and MRR@5 of the technique are both above the control's and precision@5 is not below it; otherwise dropped; "kept" means stays switchable and off, not on by default | yes, a glance |
| 4 | Who flips `reviewed`? | the maintainer, after reading `--review-multi-turn-dataset`; the agent never does, and the run waits for it | yes, the maintainer |
| 5 | Is the new test module part of a full `pytest tests/eval`? | no: collected only when its file is named (`pytest tests/eval/test_eval_multi_turn.py`); a full run stays the two modules of ADR-131 | no |
