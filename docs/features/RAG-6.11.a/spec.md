# RAG-6.11.a — evaluate GraphRAG

## Problem
RAG-6.11 built GraphRAG (ADR-149), off by default, and did not measure it. Its one wiring run was on `vector` mode and is not a result.
Nobody knows whether fusing the graph's ranking (the chunks that mention the question's entities, or an entity one relation away) with hybrid
search finds more sources than the previous best.

## Goal / business value
Goal 2 of `docs/BUSINESS_MODEL.md`: every technique is compared with the baseline, and a technique stays only if it beats the previous best.

## Scope
- In: three search-only runs of hybrid + GraphRAG on the golden dataset and three of hybrid alone on the same code as the control; the result and
  the verdict in `docs/EVALUATION.md` (the "Built, not measured" line replaced, a row in "What really works"),
  `docs/features/RAG-6.11.a/verification.md` and ADR-149 ("Measured").
- **Out (explicit):**
  - Answer scores (faithfulness, answer relevancy, context precision), the refused-case count and the latency of a chat request. GraphRAG orders
    chunks by the graph but judges them by their own distance (ADR-149), so the "not found" behaviour is not expected to change; it is not
    measured. The search cost (one model call and one Neo4j read) is read from the run times and reported, not judged.
  - Any change to code, setting defaults, the extraction prompt, `GRAPH_MAX_ENTITY_CHUNKS` (60, kept by the maintainer), the depth, the golden
    dataset, the entity cache, `scores.json` or `baseline.json`. The graph is the one built in RAG-6.11, from the same cache.
  - Tuning after seeing the result, or a second variant (`vector` mode, another cap, depth 2, with reranking): each is its own run (P2).
  - Finding out why hybrid's scores move between runs, or why a case was lost.
  - Making hybrid or GraphRAG the default.

## The previous best
Hybrid, no reranker, as in RAG-6.5.a to 6.9.a and RAG-6.11's open question 4. Self-query's narrow gain is not carried in (it is refused together
with GraphRAG anyway, ADR-149), reranking stays off, the others are dropped. The control is run again on this code, the same day.

## Verdict rule, fixed before any run (the rule of RAG-6.5.a to 6.9.a)
For recall@5 and MRR@5: **gain** = mean of the three technique runs minus mean of the three control runs; **spread** = highest minus lowest of
the three control runs.
- **Kept** (setting stays, off by default): at least one gain is larger than its spread, and neither score fell by more than its spread.
- **Mixed** (one rose and the other fell, each by more than its spread): the maintainer decides.
- **Dropped** (setting stays, off): anything else.
- precision@5 is reported and does not decide (ADR-128).

## Acceptance criteria
- [ ] AC1 Three hybrid runs and three hybrid + GraphRAG runs on one commit, each scoring 40 answerable cases; the technique's header names
  `graph (prompt 1)` and its log says `graph: built, 6489 chunks, 0 left out as failed`; the control's header and log do neither.
- [ ] AC2 `verification.md` holds the commit, commands, headers, all scores, means, spread, miss lists, the cases that changed (in or out of the
  miss lists between control and technique), durations (the extra search time is stated), the verdict and what was not verified.
- [ ] AC3 `EVALUATION.md` has the GraphRAG row in "What really works" and its "Built, not measured" line replaced; ADR-149 has a "Measured" line.
- [ ] AC4 `api/` is unchanged against the 6.11 branch, `api/eval/` included (`scores.json`, `baseline.json`).

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| The entity cache is missing in the run's checkout | the eval build stops naming `--build-graph`; the run does not count (the cache is git-ignored: the worktree links to it) | ADR-149 |
| The technique's header does not name `graph`, or the log shows chunks left out as failed | the run does not count; stop and report | AC1 |
| A model or Neo4j call fails during a run | the run is repeated whole and the failure written down (a 503 is not scored as a miss) | ADR-149, RAG-6.7.a |
| A run is given no `NEO4J_URI`/`NEO4J_PASSWORD` | the settings validator stops it at once; throwaway values on the command line are enough, the run uses its own container's (RAG-6.11 verification) | ADR-149 |
| A gain just above the spread | the rule still applies; the text says how many cases it is | RAG-6.5.a |
| Review of PR #55 changes `api/` after the runs | the numbers hold for the measured commit only; rerun if search, the graph build or the cache key changed | this spec |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Previous best | Hybrid only (RAG-6.11 open question 4) | assumed |
| 2 | One run or three of each? | Three of each, because hybrid alone moves between runs | assumed, as in 6.5.a to 6.9.a |
| 3 | Answer scores | Not measured, as in 6.5.a to 6.9.a; a full run is its own ticket if the search verdict is "kept" | assumed |
| 4 | Wait for PR #55 or stack on its branch | Stack on it: `feat/RAG-6.11.a-eval-graphrag` from `feat/RAG-6.11-graphrag`, PR base that branch | requested ("on top of this 6.11") |
