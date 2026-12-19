# Plan — RAG-6.5.a, evaluate HyDE

Approved-by: Volodymyr · 2026-12-19

Amended 2026-12-19 after R1, on the maintainer's instruction in chat: three runs of each, run later. The one-run version of this plan was
signed by Volodymyr on 2026-12-19; this version was signed the same day, before the remaining runs.

Spec: `docs/features/RAG-6.5.a/spec.md`. Precedent: `docs/features/RAG-6.3.a/verification.md` (search module only, docs only).
No code changes. Size: S. Machine time: about 50 minutes for the four runs left, started when the maintainer says.

## Branch
`feat/RAG-6.5.a-eval-hyde` from `feat/RAG-6.5-hyde` (draft PR #41, not merged). Draft PR with base `feat/RAG-6.5-hyde`, so its diff is
docs only; if #41 merges first, rebase onto `main` and use that base. `dump.rdb` and `.serena/` stay out of this PR (C1, A6).

Since signing: #41 was merged into `main` (`54032f7`), so the PR's base is `main`, and a code fix would be its own PR from `main`.

## Requirements

### R1 — control runs: hybrid, three times
- done once as first planned: it did not reproduce the recorded scores, and a second run of the same code differed again
  (`verification.md`). Hybrid's scores move between runs, so one run cannot decide.
- left: one more run, so that three runs share the code of `489f46f`.
- execute:
  `RETRIEVAL_MODE=hybrid RETRIEVAL_RERANK=false RETRIEVAL_MULTI_QUERY=false RETRIEVAL_HYDE=false uv --directory api run --group eval pytest tests/eval/test_eval_search.py -p no:cacheprovider`
- proves it: 1 passed; header says hybrid, no reranker.

### R2 — technique runs: hybrid + HyDE, three times
- execute: the R1 command with `RETRIEVAL_HYDE=true`, three times, one after another.
- proves it: 1 passed each; header names HyDE; 40 cases scored, 6 left out.
- where: R1's last run and R2 run from a separate worktree at this branch's commit (`git diff 489f46f -- api` is empty), so that
  other work in the main checkout cannot leak into them. Output is kept in the session scratchpad.
- on failure: this is the first run of the HyDE eval fixture. If a run fails for any reason, stop and report. A code fix is its own commit
  on `feat/RAG-6.5-hyde` (#41), never in this PR; then R1 and R2 are run again on the new commit.

### R3 — record and apply the verdict rule (spec "Verdict rule")
- `verification.md`: commit, command, headers, all six runs, means and spread, miss lists, cases found and lost, durations, verdict, Not verified.
- `docs/EVALUATION.md`: HyDE row in "What really works" (means of search-only runs, not in `scores.json`), one bullet under it, the
  "built, **not measured**" line replaced, and a note that hybrid's search scores move between runs, so earlier one-run comparisons are
  weaker than they read.
- `spec.md`: acceptance criteria ticked.
- proves it: the numbers match the printed reports; `uv --directory api run pytest tests/unit/test_committed_scores.py` passes;
  `git diff --stat` against the base lists only files under `docs/`.

## Contracts
None. `scores.json`, `baseline.json`, the golden dataset and `openapi.json` are not touched.

## Risks
| Risk | Cheapest check |
|------|----------------|
| Three runs still do not separate HyDE from the noise | the verdict rule says "dropped" then; the spread is written beside the means |
| The machine swaps while other work runs beside the eval, and a model call times out | do not run tests or the stack during the runs; check `ollama ps` |
| A gain of one case is read as proof | name the changed cases; one case is 0.025 of recall |

## Docs
`EVALUATION.md` and the feature folder. No ADR, glossary or architecture change.
