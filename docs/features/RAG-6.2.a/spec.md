# RAG-6.2.a — Wire hybrid search and reranking into the eval tests

Follow-up of RAG-6.1 (ADR-134) and RAG-6.2 (ADR-135), as RAG-5.4.a followed 5.4. Needs PR #32 (RAG-6.2) merged first.

## Problem
Both techniques are built and switchable, but the eval cannot use them. `tests/eval/test_eval_search.py` and `test_eval_answer.py` build
`RetrievalService` with its defaults, so `RETRIEVAL_MODE=hybrid` or `RETRIEVAL_RERANK=true` would still measure vector search. And
`RunSettings` has no field for them, so `scores.json` could not tell such a run from run 0. A comparison with run 0 (goal 2) is impossible until
both are fixed. A run that silently measured the baseline would be worse than no run (P2).

## Goal / business value
Goal 2 (measured search quality): the next PRs can run the eval once per technique, each labelled with the settings it was measured under.
This ticket changes no number and makes no measurement.

## Scope
- in: one place that builds `RetrievalService` from `Settings` (`from_settings`), used by the app and by both eval tests, so they cannot drift again;
  six new `RunSettings` fields with defaults equal to run 0; the eval report headers print them; a reranker preflight that fails the run at the start
  when `RETRIEVAL_RERANK=true` and the host server is down or is not the pinned model; docs for how to run each technique.
- **out (explicit):**
  - Any eval run for a technique, any new row in `EVALUATION.md` or entry in `scores.json` (P2: one change per run; the follow-up PRs).
  - Run 0 (`baseline.json`), the floor, the golden dataset, the frozen settings, the regression rules, and every default of `app/config.py`.
  - Changes to metrics, the prompt, `k`, the judge, or the Ragas code.
  - Latency measurement, a health probe or a Langfuse span for the reranker, the rerank score in `/search`.

## Acceptance criteria
- [ ] AC1 Given the defaults, then `RunSettings` of a run equals run 0's (`baseline.json` `settings`), `ScoreHistoryFile.render(load(committed scores.json))` is byte-for-byte
      the committed file, and `baseline.json` and `scores.json` still load; no committed file is in the diff.
- [ ] AC2 Given `RETRIEVAL_MODE=hybrid`, `RETRIEVAL_RERANK=true` or other pool sizes, then both eval tests build the service with exactly those values, and the
      `RunSettings` they record is read from that service, not from a second copy of the settings.
- [ ] AC3 Given hybrid or reranking, then the entry differs from run 0 in `RunSettings` (so `ScoreRegression` treats it as another series and asks for
      `EVAL_NEW_BASELINE`, as for any other setting); a field that does not apply (`candidates` in vector mode, the rerank fields with reranking off) is stored as
      its default, so an irrelevant value never makes two runs "different".
- [ ] AC4 Given `RETRIEVAL_RERANK=true` and no server at `RERANK_URL`, or a server whose model is not `bge-reranker-v2-m3-Q8_0.gguf`, then the eval fails before the
      ingestion with a message naming the host (an error, never a skip, ADR-129).
- [ ] AC5 Given the reranker, then the model recorded in `RunSettings.rerank_model` is the file name the server reports, never its full path (the path holds a home folder
      and `scores.json` is public).
- [ ] AC6 The app builds its service through the same `from_settings`; `/search` and the chat behave as before (the existing HTTP integration tests pass unchanged).
- [ ] AC7 `ruff`, `format`, `mypy`, the unit suite, `pytest` and `--export-openapi --check` pass; `api/openapi.json` unchanged.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| Hybrid with reranking | both recorded: mode, rrf_k, candidates, rerank, pool, model | AC2 |
| Vector mode with a stray `RETRIEVAL_CANDIDATES` set | not recorded (stored as default) | AC3 |
| A run with other settings and no `EVAL_NEW_BASELINE` | the entry is written; the unit test on the committed file asks for the reason, as today | AC3 |
| Reranker up, but another model file | preflight fails naming the file it reports | AC4 |
| Eval run on the host, `RERANK_URL` left at `http://localhost:8081` | correct: pytest runs on the host, not in a container | RUNBOOK |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| A1 | Base branch? | **Decided 2026-12-17:** wait for #32 to merge, branch from `main`; #32 merged as `3db0a97` | no |
| A2 | Keep the committed history untouched? | yes: `RunSettings` leaves the six new keys out of its JSON form while they hold their default, so `scores.json`, `baseline.json` and run-0-like runs keep the old bytes | no |
| A3 | Where does the model name come from? | `GET /v1/models` `data[0].id` of the server (R0 of this ticket: a bare file name; the `/rerank` reply holds the full path), reduced to a file name anyway | no |
| A4 | Refactor `app/dependencies.py` for this? | yes, one call to `RetrievalService.from_settings`: the drift is the bug; the existing provider and HTTP tests cover it | yes, flagged in the PR |
