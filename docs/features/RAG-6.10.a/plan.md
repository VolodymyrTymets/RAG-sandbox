# RAG-6.10.a — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     Format: Approved-by: <name> · <date>. Only a line outside comments and code blocks counts. -->
Approved-by: Volodymyr · 2026-12-23

Spec: `docs/features/RAG-6.10.a/spec.md`. Pattern followed: `docs/features/RAG-6.9.a/plan.md` (control and technique in turn, a verdict rule
fixed first, docs under `docs/features/`), and `app/services/eval/multi_turn_scorer.py` + `tests/eval/test_eval_multi_turn.py` (a second scorer
over a searcher, collected only when its own file is named, ADR-140).
Size: M (one small class, one eval module, then about 5 hours of runs). Machine time: 6 search runs (about 10 to 15 minutes each) and 2 full
runs (about 1 hour each, the loop adds about 2 s per grading).

## Branch
`feat/RAG-6.10.a-eval-corrective` from `main` (RAG-6.10 is merged: #52 and #53). Draft PR to `main`. `dump.rdb` and `.serena/` stay out.

## Contract changes
- boundary, schema, `openapi.json`: none. Generated output: none.
- data: `api/eval/scores.json` gains two entries, written by the two full runs (never by hand, ADR-131). `baseline.json`, the golden dataset and
  the development database are not touched.

## Requirements (ordered)

### R1 — `GraphSearcher` (S)
- files: `api/app/services/eval/graph_searcher.py` (new), `api/tests/unit/test_graph_searcher.py` (new).
- layer: services/eval (a class with the `Searcher` protocol of `retrieval_scorer.py`; no module functions, `api-service-classes.md`).
- behaviour: `search(question, k)` runs `GraphBuilder.run(graph, question, [], TurnContext(chat, grader, reformulator))`, takes the first
  `ChunksEvent`, sets `context.stop` and closes the stream, so the answer is not waited for (`generate` has already started the answering
  stream by then, `nodes.py:93-97`, and the stop closes it; a piece may or may not arrive first, so nothing here promises none); returns `chunks[:k]`. `k` other than
  `chat.retrieval_top_k` raises `ValueError` (the loop's search uses the chat's `k`). `unanswered(questions)` returns how many of them end with
  no chunk: the printed count of R2, in the class and tested, not in the test module.
- test (real compiled graph, fakes from `tests/utils/`): the accepted search's chunks; `[]` for a turn that ends "not found"; a rejected then
  accepted search returns the second set; with a fake model held before its first piece, `search` returns and the fake's stream is closed (`closed_event`, zero pieces read); `unanswered` counts the empty ones; `k`
  mismatch raises.
- executed how: `uv --directory api run pytest tests/unit/test_graph_searcher.py`, then one real question through it in a scratch script
  (compose DB, real `qwen3:8b`), timing a case to see what the stopped generation costs (risk 1).

### R2 — the graph-search eval module and the header (M)
- files: `api/tests/eval/test_eval_graph_search.py` (new); `api/tests/utils/eval/run_settings.py`: `RunSettingsBuilder.describe` takes a new
  `corrective_max_retries: int | None` argument (built from `Settings`; `None` leaves the text byte-identical, so run 0's header does not
  change) and adds `· corrective (max N retries)` when set; `api/tests/eval/test_eval_search.py`, `api/tests/eval/test_eval_answer.py` and the
  new module pass it, so the full run's log says `corrective` too; `api/tests/unit/test_eval_run_settings.py` (a case with the loop on and
  one proving `vector · no reranker` is unchanged while it is off); `api/tests/conftest.py` (add the file to `BY_FILE_ONLY`: collected only
  when its own file is named, as ADR-140).
- layer: eval level and test utilities.
- behaviour: the same fixtures as `test_eval_search.py`; builds the graph, `ChunkGrader.from_settings`, `QueryReformulator.from_settings`; scores
  with `RetrievalScorer(GraphSearcher(...))`; prints the report and, under it, how many of the 6 not-answerable questions end with no chunk
  (printed, no floor, not in `scores.json`). Writes nothing to `scores.json`.
- test: `uv --directory api run pytest tests/eval --collect-only -q` does not list `test_eval_graph_search.py`, and the same command naming the
  file collects it (the output is R2's evidence; `test_marker_assignment.py` tests `file_requested`, not the list, so there is no unit test of
  `BY_FILE_ONLY`); `test_eval_run_settings.py` covers the header.
- docs in R2: the `api/tests/` row of `docs/ARCHITECTURE.md` names this module next to `test_eval_multi_turn.py` as collected by file.
- executed how: one control run of the module (about 10 minutes) as a smoke test: `1 passed`, 40 cases scored, header without `corrective`.

### R3 — the runs (S, machine time)
- files: none in the repo except `api/eval/scores.json`, appended by the two full runs; raw output kept in the session scratchpad.
- before: the signature confirms spec question 5 (the verdict limits); no run starts without it.
- where: a separate worktree at the commit of R2 (clean tree, so each score entry records a clean commit), with links to the main checkout's env
  files and `api/assets`. The compose stack is stopped during the runs (`docker compose stop`, volumes kept) and started again after; nothing else
  heavy runs (P4). Runs go one after another, never in parallel.
- search runs, control, technique, control, technique, control, technique (`-s`):
  `RETRIEVAL_MODE=hybrid RETRIEVAL_RERANK=false RETRIEVAL_MULTI_QUERY=false RETRIEVAL_HYDE=false RETRIEVAL_SELF_QUERY=false RETRIEVAL_MMR=false RETRIEVAL_SMALL_TO_BIG=false RETRIEVAL_CONTEXTUAL=false CHAT_QUERY_REWRITE=false CHAT_CORRECTIVE=false uv --directory api run --group eval pytest tests/eval/test_eval_graph_search.py -p no:cacheprovider -s`
  and the same with `CHAT_CORRECTIVE=true`.
- full runs, control then technique: the same environment with `EVAL_NEW_BASELINE="hybrid, graph path"` and
  `EVAL_NEW_BASELINE="corrective RAG"`, command `uv --directory api run --group eval pytest tests/eval -p no:cacheprovider -s`.
- test: every run `1 passed` (the full run: both modules); headers as in AC2; the technique's log and `scores.json` entry say `corrective`.
- the two entries reach the PR: the worktree is a branch of the PR branch at R2's commit; its `scores.json` change is committed there and
  merged or cherry-picked into `feat/RAG-6.10.a-eval-corrective`, never retyped (ADR-131); `test_committed_scores.py` runs on the PR branch.
- on failure: stop and report. A code fix goes in R1 or R2 and all runs start again, because the measured commit changes.

### R4 — record the result and apply the verdict rule (S)
- files: `docs/features/RAG-6.10.a/verification.md` (new), `docs/EVALUATION.md` (a row in "What really works", one bullet, the "Wired, not
  measured" line replaced, the answer-score log if the two entries are quoted), `docs/decisions/ADR-148-corrective-turn-graph.md` ("Measured"
  line; the decision is not rewritten), `docs/features/RAG-6.10.a/spec.md` (criteria ticked), `docs/DOMAIN_GLOSSARY.md` (`GraphSearcher`),
  `.claude/rules/api-project-structure.md` (the `eval/` row names it; an ask-first path, **needs confirmation**: if refused, it is filed in the PR
  body as a doc gap, E2).
- test: `uv --directory api run pytest tests/unit/test_committed_scores.py tests/unit/test_baseline_frozen.py` passes with the two new entries;
  `git diff --stat main` lists code only under `api/app/services/eval/`, `api/tests/` and `api/eval/scores.json`.
- executed how: each number checked against the printed reports and the two `scores.json` entries.

## Docs to update in this PR
The files of R4, this plan and the spec. `docs/ARCHITECTURE.md` flow 7: one sentence on the graph search eval.

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| Stopping at the first `ChunksEvent` still lets `generate` call the answering model for a moment | slower runs, a busy Ollama, no effect on scores | R1's timing check on one real question before R2 |
| The graph applies the chat's `RETRIEVAL_MAX_DISTANCE`, which the raw search scorer does not | recall@5 differs from every earlier hybrid row: the new rows are not comparable with them | the control is run through the same graph, so only the two sides are compared; the text says so |
| One full run per side cannot separate the loop from the sampling noise (faithfulness moves about 0.025) | the answer verdict is a size, not a proof | said in the verdict; a larger gap or a refused-count change is the signal |
| R0's grader rejected 2 of 4 good sets, so the loop may cost recall and add refusals | verdict "dropped": a valid result, not a failure | the 3 search runs show it in 30 minutes, before the 2 hours of full runs |
| The newest `scores.json` entry is worse than the one before | the regression unit test fails | both full runs carry `EVAL_NEW_BASELINE`; `test_committed_scores.py` is run after |
| A run fails late (Ollama or memory) | time lost, the order is broken | the log is read after each run; a failed run is repeated in its place and recorded |

## Assumptions
- Hybrid only, no query rewriting, self-query or reranking, in both arms; `CHAT_CORRECTIVE_MAX_RETRIES` stays 2.
- The golden dataset has no follow-ups, so `CHAT_QUERY_REWRITE` is off and untested here.
- The verdict is about hybrid plus the loop (ADR-148). It says nothing about `vector` mode.
- The two full-run entries in `scores.json` are the only change to committed eval data.
