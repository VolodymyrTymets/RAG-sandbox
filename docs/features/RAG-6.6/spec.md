# RAG-6.6 — Self-query: a docs-section filter taken from the question

## Problem
A question often names its area of the docs ("in a WebSocket gateway", "with GraphQL"), but the search ranks all 6489 chunks alike, so a chunk from
another area that reads similarly can push the right one out of the top 5.

## Goal / business value
Goal 1 (learn a technique: self-query) and goal 2 (it is measured against the previous best, in RAG-6.6.a).

## Scope
- in: `RETRIEVAL_SELF_QUERY`, off by default. The local chat model picks at most one docs section for a question. The section's ranking is fused (RRF) with
  the ranking over all chunks. A section is the top folder of `documents.source_path`. It applies to `/search` and the chat.
- **out (explicit):** the eval run and its row in the results log (6.6.a); a hard filter; stored chunk metadata, migrations, re-ingestion; filters on
  anything but the section; more than one section; rewriting the query text; client changes; showing the chosen section to the user; combining with
  HyDE or multi-query; a new dependency (no LangChain `SelfQueryRetriever`); making it the default.

Both behaviours above (soft fusion, section from the file path) were decided by the maintainer on 2026-12-19.

## Acceptance criteria
- [ ] AC1 Given the setting off, when searching in `vector` or `hybrid`, then the model is never asked and the chunk ids equal those of `main`.
- [ ] AC2 Given it on and the model picks a section, then a chunk of that section that the unfiltered pool misses can be returned.
- [ ] AC3 Given it on, then a chunk outside the section can still be returned: the filter never removes one from the unfiltered ranking before fusion.
- [ ] AC4 Given the model picks no section, then the result equals the result with the setting off.
- [ ] AC5 Given a returned chunk, its distance is to the question, so the chat's "not found" limit reads what it read before.
- [ ] AC6 Given a section with few chunks, the filtered ranking returns `min(pool, live chunks of the section)` chunks.
- [ ] AC7 Given the model does not answer or its reply is unusable, then 503, with no fallback; no log holds the question or the reply.
- [ ] AC8 Given it on together with `RETRIEVAL_MULTI_QUERY` or `RETRIEVAL_HYDE`, then the app refuses to start and names both.
- [ ] AC9 `scores.json` and `baseline.json` keep their bytes; an eval run with the setting on records `self_query`.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| File in the corpus root (16 files) | has no section; still found by the unfiltered ranking | maintainer (file path) |
| Question names no area, or two | the model picks none, or one | assumption |
| Model picks the wrong section | rank fusion interleaves the two lists: at top 5 the unfiltered ranks 1-2 stay for certain, rank 3 by tie-break, 4-5 are pushed out. Measured in 6.6.a | maintainer (keep RRF, 2026-12-19) |
| No documents with a folder | no model call, plain search | assumption |
| `hybrid` mode | the section filters both legs of the filtered ranking | assumption |
| Reranking on | reorders the fused pool, with the original question | assumption |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Can it run with HyDE or multi-query? | No: one query-planning step at a time, one change per run (P2) | no |
| 2 | Does the model see more than the section names? | Yes: each section's page names, read from the database. R0 showed folder names alone are not enough (maintainer, 2026-12-19) | decided |
