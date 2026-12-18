# RAG-6.4.a — evaluate query rewriting: retrieval only, 1 run, on the multi-turn set

Recorded 2026-12-18. The numbers are copied from the report the run printed; the log itself is not kept in the repo, and nothing was written to `api/eval/scores.json`.

## Run
```
RETRIEVAL_MODE=hybrid RETRIEVAL_RERANK=false RETRIEVAL_MULTI_QUERY=false uv --directory api run --group eval pytest tests/eval/test_eval_multi_turn.py -q -p no:cacheprovider
```
- Code: branch `feat/RAG-6.4.a-eval-query-rewriting` at `fb6825a`. The run read the maintainer's `reviewed: true` while it was still an uncommitted edit (sha256 `cbbbe3749d66`); it was committed afterwards, unchanged, as `80357f8`. The only other changes in the tree were untracked `.serena/` and `dump.rdb`.
- Hybrid, no reranker (the maintainer kept reranking off, 2026-12-18), no multi-query: the two arms differ by the rewrite only (P2). The control is the previous best for this set (spec, open question 1).
- `1 passed in 526.28s (0:08:46)`: the ingestion of 193 files and the 24 searches and 12 rewrites.
- Before the run, with `reviewed: false`, the same command failed at the `multi_turn_dataset` fixture and printed only the `settings:` phase: no database, no ingestion (AC1). `pytest tests/eval --collect-only` listed 9 tests and not the new module; naming the file listed one (AC9).

## Report
```
retrieval-only, 1 run, nothing written to eval/scores.json · k=5 · chunk_size=1000 chunk_overlap=200
embedding model bge-m3 at localhost:11434
stored 193 documents, 6489 chunks · corpus digest 74f4474ddc44 · multi-turn dataset sha256 cbbbe3749d66
retrieval hybrid · rrf_k=60 candidates=20 · no reranker
query rewriting · qwen3:8b at temperature 0 · last 3 turns
scored 12 follow-up cases
                 control (as asked)   technique (rewritten)
recall@5        0.4167 (5/12)      0.6667 (8/12)
MRR@5           0.2319               0.5417
precision@5     0.0833               0.1333
cases: 7 better, 2 worse, 3 same with the rewrite
m001: control 4, rewritten 1 (better)
  follow-up: How do I apply it to a single method only?
  rewrite:   How do I apply a guard to a single method in NestJS?
m002: control miss, rewritten 1 (better)
  follow-up: Can it be registered for the whole application?
  rewrite:   Can a guard in NestJS be registered for the whole application?
m003: control miss, rewritten miss (same)
  follow-up: What method must it implement?
  rewrite:   What method must a pipe implement in the NestJS framework?
m004: control miss, rewritten 2 (better)
  follow-up: What happens if it cannot convert the parameter?
  rewrite:   What happens if a pipe in NestJS cannot convert the parameter?
m005: control miss, rewritten miss (same)
  follow-up: How do I attach it to a controller or a single method?
  rewrite:   How do I attach an interceptor to a controller or a single method in NestJS?
m006: control miss, rewritten miss (same)
  follow-up: Can I pass an instance of it instead of the class?
  rewrite:   Can I pass an instance of an interceptor instead of the class in NestJS documentation?
m007: control 3, rewritten 1 (better)
  follow-up: Which argument sets the HTTP status code?
  rewrite:   In the NestJS framework documentation, which argument is used to set the HTTP status code when throwing an HttpException?
m008: control miss, rewritten 2 (better)
  follow-up: Which of them is the default?
  rewrite:   What is the default injection scope in the NestJS framework?
m009: control 5, rewritten 1 (better)
  follow-up: What happens to a controller that depends on such a provider?
  rewrite:   What happens to a controller that depends on a provider with the REQUEST scope?
m010: control 1, rewritten miss (worse)
  follow-up: Can its providers be used by other modules by default?
  rewrite:   Can the providers of a NestJS module be used by other modules by default?
m011: control miss, rewritten 1 (better)
  follow-up: How does Nest know which one handles a request?
  rewrite:   How does NestJS determine which controller handles a request?
m012: control 1, rewritten 2 (worse)
  follow-up: How do I enable the shutdown ones?
  rewrite:   How do I enable shutdown lifecycle hooks in NestJS?
```

## Scores
| | control (as asked) | technique (rewritten) |
|---|---|---|
| recall@5 | 0.4167 (5/12) | 0.6667 (8/12) |
| MRR@5 | 0.2319 | 0.5417 |
| precision@5 | 0.0833 | 0.1333 |

7 cases better, 2 worse, 3 the same. No rewrite equalled its question.

## Verdict
Rule fixed in the plan before the run: kept when recall@5 and MRR@5 are both above the control's and precision@5 is not below it. All three hold, so rewriting is **kept**: the setting stays, and stays off. Making it the default is a new baseline (its own PR, an ADR, answer scores).

Read by case, not only by mean:
- Gains: m001, m002, m004, m007, m008, m009, m011. Follow-ups whose subject was "it" or "them" ("How do I apply it...", "Which of them is the default?") got the subject back ("a guard", "injection scope") and found their source.
- Losses: m010 (found at 1 as asked, missed after the rewrite) and m012 (1 to 2). m010's follow-up already named its subject ("Can its providers be used..."); the rewrite reworded it to "the providers of a NestJS module" and lost the chunk. That is the cost ADR-139 named for a question that nearly stands alone.
- Still missed both ways: m003, m005, m006 (a pipe's `transform()`, attaching an interceptor, passing an interceptor instance). The rewrite named the subject correctly each time, so the miss is the search, not the history.

## Not verified
- Twelve cases: one case is 0.0833 of recall, so 3 more sources found is a lead of 3 cases, not a proof. One run, and nothing here shows that Ollama returns the same rewrites on a second one (temperature 0, but not seeded). The report prints each rewrite, so a second run can be compared by hand.
- The cases were written by the agent and read by the maintainer; they were drafted from the same corpus the search reads, and every follow-up was written to need its history. A real chat holds a mix.
- Questions that already stand alone with a history (the cost seen in m010) were not measured as a set: that is another change for another run (P2).
- Answer scores, refusals ("not found in the docs" after a rewrite) and latency were not run; the rewrite adds one model call per follow-up (1 to 2 s warm seen in 6.4).
- Reranking and multi-query were off; rewriting on top of reranking was not tried.

## Checks of the change
| Check | Result |
|-------|--------|
| `ruff check`, `ruff format --check`, `mypy` | all checks passed, 337 files already formatted, no issues in 333 source files |
| `pytest -m "not db and not redis"` | 1612 passed, 407 deselected |
| everything, with Docker (`pytest`) | 2019 passed in 111.55s; `pytest tests/eval --collect-only` lists the same 9 tests as `main`, the new module only when named |
| `git diff --exit-code -- api/eval/scores.json api/eval/baseline.json api/eval/golden_dataset.json api/openapi.json` after the run | no output, exit 0 |
| deviations from the signed plan | the `file_requested` tests are in `test_marker_assignment.py` (there is no `test_markers.py`); the frozen-file diff also covers `multi_turn_dataset.json`; the test lists `multi_turn_dataset` first so the check runs before the ingestion |
