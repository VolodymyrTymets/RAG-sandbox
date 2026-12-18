# RAG-6.4.a — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr · 2026-12-18

Pattern followed: `api/app/services/eval/retrieval_scorer.py` (a scorer that holds no database or model: the search is handed in, so a fake scores in a unit test and the
real index in an eval test; the ADR-128 rule and report), `api/tests/eval/test_eval_search.py` and `api/tests/eval/conftest.py` (one eval module, session fixtures for the ingested database and
the dataset check), and `docs/features/RAG-6.3.a/verification.md` (a retrieval-only run recorded by hand, nothing written to `scores.json`). No new pattern.
Branch: `feat/RAG-6.4.a-eval-query-rewriting`, from `main` at `3191dc1` (PR #38, RAG-6.4, merged).
Not an eval run yet: R1 to R3 are code and unit tests; R4 is the one run, and it waits for the maintainer to read the set (see "Before R4").

## Contract changes
- boundary: none. No route, schema or CLI flag; `api/openapi.json` is not regenerated.
- data: none. `multi_turn_dataset.json` is read, never written; `scores.json`, `baseline.json`, `golden_dataset.json` are untouched (P2).
- generated output: none.

## Requirements (ordered, each independently verifiable)

### R1 — One matching rule for both scorers (S)
- files: `api/app/services/eval/retrieval_scorer.py` (change: the body of `_score_case` becomes a public static `rank_of(source, chunks) -> tuple[int | None, int]`, the rank and the right count; `_score_case` calls it. No behaviour change).
- layer: service (eval).
- test: the existing `tests/unit/test_retrieval_scorer.py` and `test_committed_scores.py` unchanged and green; one new case for `rank_of` (first right chunk wins, two neighbours holding the excerpt give right = 2).
- executed how: `uv --directory api run pytest tests/unit/test_retrieval_scorer.py`; `git diff` shows no change to a test's expected value (B3).
- risk: none; it only moves code, so the golden numbers cannot change.

### R2 — `MultiTurnScorer`: two arms, one rule (M)
- files: `api/app/services/eval/multi_turn_scorer.py` (new: `MultiTurnScorer(searcher, rewriter, k)`, `.score(dataset) -> MultiTurnReport`; `CaseComparison` with the rewrite, the control rank and the technique rank;
  `ArmScores` with recall, MRR and precision over the 12 cases, built with `RetrievalScorer.rank_of`; `MultiTurnReporter.render(report, header)`); it holds no database or model.
- layer: service (eval). It takes the searcher as `Searcher` (the Protocol of `retrieval_scorer.py`) and the rewriter as `QueryRewriting` (ADR-139), so a fake serves in a unit test.
- logic: for each case, in order and one after the other (the same load every run): the control searches `case.question`; the technique calls `rewriter.rewrite(case.question, [StoredTurn(...) for each history turn])` and searches the result.
  A `QueryRewriteUnavailable` is not caught: the run fails (AC4). Empty dataset raises `NothingToScoreError`. A rewriter whose `history_turns` is 0 (no model, rewriting off) is refused at construction, because `rewrite` would then hand every question back and the technique arm would silently equal the control (AC10).
- test: `api/tests/unit/test_multi_turn_scorer.py` (new): numbers of both arms on made-up chunks (hit at 1, hit at 3, miss, a case whose rewrite fixes the miss), the rewriter gets the history as `StoredTurn` in order and the follow-up as asked,
  the control never calls the rewriter, a rewriter with `history_turns` 0 is refused, an unchanged rewrite is counted, a rewriter that raises fails the score and nothing is returned, the report names every case, an empty dataset is refused.
- executed how: `uv --directory api run pytest tests/unit/test_multi_turn_scorer.py`; the real thing is R3 and R4.
- risk: the arms share one `RetrievalService`, which keeps no state between searches (checked in the 6.4.0 byte-identical lists), so order cannot move a score.

### R3 — The eval test and its fixtures (M)
- files: `api/tests/conftest.py` and `api/tests/utils/markers.py` (change: `pytest_ignore_collect` skips `tests/eval/test_eval_multi_turn.py` unless a command-line argument names that file, by a new `file_requested` next to `eval_requested`; every other eval module keeps its rule),
  `api/tests/eval/test_eval_multi_turn.py` (new: asserts the numbers are numbers, prints the report with `capsys.disabled()` as `test_eval_search.py` does, `record_property` for the six scores; it does not use `score_sheet`),
  `api/tests/eval/conftest.py` (change: fixture `multi_turn_dataset`, session scope, asks for `eval_settings` and fails on `reviewed is not True` or a digest that differs from the corpus, before `ingested_settings`; fixture `query_rewriter`, built with
  `QueryRewriter.from_settings(settings with chat_query_rewrite=True)`, so the model, temperature and `CHAT_REWRITE_HISTORY_TURNS` are the app's), `api/tests/utils/eval/` (change only if the header needs a helper).
- layer: test (the eval level, ADR-129: collected only on its path).
- header printed: the retrieval line of `RunSettingsBuilder.describe`, plus `query rewriting · qwen3:8b · temperature 0 · last N turns`, the dataset sha256 and the corpus digest.
- test: `tests/unit/test_markers.py` (change: `file_requested` true for the file, for `file::test`, false for the directory and for another file); `pytest tests/eval --collect-only -q` lists the same tests as on `main` (AC9) and `pytest tests/eval/test_eval_multi_turn.py --collect-only -q` lists exactly one; with `reviewed: false` (the state today) that run fails at the fixture before any ingestion: AC1 shown for real.
- executed how: the failing-at-once run now; the passing run is R4.
- risk: a full run must stay the two modules of ADR-131, or an unread set (or one `QueryRewriteUnavailable`) would cost the entry of an hour-long run (`ScoreSheet.missing` counts any failed test). Hence the explicit-file rule; ADR-140 records it, and the RUNBOOK and EVALUATION full-run command do not change.

### R4 — The run and the record (M)
- files: `docs/features/RAG-6.4.a/verification.md` (new: command, commit, header, both arms' scores, the table of cases, verdict, not verified), `docs/EVALUATION.md` (change: a row in "What really works" that names the 12-case multi-turn set and says "control arm of the same run, printed, not in `scores.json`" in both columns, as the multi-turn row of 6.3.a does, so it is never read against the hybrid row's golden-set numbers; the query rewriting line no longer says "no scores"; the verdict),
  `docs/decisions/ADR-140-multi-turn-retrieval-eval.md` (new: the method: two arms in one run, the control is the previous best for this set, rule for the verdict, nothing in `scores.json`, why a separate set; the module outside a full run so ADR-131's definition of a full run holds; it overrides two lines of ADR-139, which said 6.4.a would add a `RunSettings` field and give the eval a history-aware answer path: neither is built), `docs/decisions/ADR-139-query-rewriting.md` (change: Status becomes `accepted; amended by ADR-140 (no RunSettings field, no history-aware answer path)`, as ADR-131 shows, and those two lines get a pointer), `docs/DOMAIN_GLOSSARY.md` (change: control arm, technique arm), `docs/RUNBOOK.md` (change: the command), `docs/ARCHITECTURE.md` (change: flow 7 and the eval row, one sentence).
- layer: docs, and one run.
- executed how (Docker, Ollama with `bge-m3` and `qwen3:8b`, the corpus, the `eval` group; about 10 minutes, ingestion is most of it):
  `RETRIEVAL_MODE=hybrid uv --directory api run --group eval pytest tests/eval/test_eval_multi_turn.py -q -p no:cacheprovider`. One run. `git diff --exit-code -- api/eval/scores.json api/eval/baseline.json api/eval/golden_dataset.json api/openapi.json` is empty afterwards.
- verdict rule, fixed here, before the run: **kept** when the technique's recall@5 and MRR@5 are both above the control's and its precision@5 is not below it; otherwise **dropped**. Kept means the setting stays and stays off; making it the default is a new baseline (own PR, ADR, answer scores). Twelve cases make one case 0.0833 of recall: the verdict states it, and does not call a one-case lead proof.
- risk: the result can be a draw or a loss; that is a result (6.3.a was one) and is recorded as it is.

Before R4, and recorded in `verification.md`: `uv --directory api run ruff check .`, `ruff format --check .`, `mypy` and `pytest -m "not db and not redis"` (AC8); the full `pytest` with Docker once at the end.

## Before R4 (a human, not the agent)
- [x] Read `uv --directory api run python -m app.cli --review-multi-turn-dataset`, fix any case that is wrong, and set `"reviewed": true` in `api/eval/multi_turn_dataset.json` in a commit of your own (F2, P2: I do not edit the set). R1 to R3 do not wait for it; the run does.

## Docs to update in this PR
- [x] docs/features/RAG-6.4.a/spec.md (acceptance criteria checked off) and `verification.md`
- [x] docs/EVALUATION.md (row, verdict, the query rewriting line), docs/RUNBOOK.md (the command and what a failure at the fixture means)
- [x] docs/DOMAIN_GLOSSARY.md (control arm, technique arm), docs/ARCHITECTURE.md (flow 7: the multi-turn eval, no `scores.json`)
- [x] docs/decisions/ADR-140 (the method, the verdict rule, the explicit-file collection) and a pointer in ADR-139

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| The set is unread (`reviewed: false`) or a case is weak | the run cannot start, or scores a bad case | AC1 fails the fixture at once; the maintainer reads the sheet before R4 |
| 12 cases are too few to separate the arms | a verdict on one or two cases | the report lists every case's two ranks, so the verdict is read by case; the rule and the size are stated in the record |
| The model words a rewrite differently on another run, with no stored seed | one run is not repeatable to the digit | the report prints each rewrite, so a second run is a hand comparison; the scope doc asks for one run |
| The explicit-file rule hides a module someone expects in a full run | the multi-turn run is forgotten | the RUNBOOK and ADR-140 say it is run by file, once per technique, like the retrieval-only runs of 6.3.a |

## Assumptions
- The spec's open questions 1 to 5; 1 and 3 are the ones to glance at (what "previous best" means for this set, and the verdict rule).
- Complexity: R1 S, R2 M, R3 M, R4 M. Nothing exceeds a day; if the rewriter is down at R4, stop and report (F2), do not fall back.
- Not verified here: answer quality and refusals with rewriting on; whether rewriting hurts a question that stands alone; latency (+1 to 2 s per follow-up was seen in 6.4, not measured in the run).
