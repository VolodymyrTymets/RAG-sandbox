# RAG-6.8 — Parent document / small-to-big: match small pieces, answer from the whole chunk

## Problem
A chunk is up to 1000 characters and one embedding stands for all of it. A question that matches one sentence of a chunk can be outweighed by
the rest, so the right chunk ranks below the top 5.

## Goal / business value
Goal 1 (learn small-to-big retrieval) and goal 2 (it is measured against the previous best, in RAG-6.8.a).

## Scope
- in: **child chunks** of about 300 characters cut from each live chunk (the **parent**), embedded with bge-m3, built by a command.
  With `RETRIEVAL_SMALL_TO_BIG=true` the vector ranking matches children and returns their parents, each once, best child first. Parents go to
  the reranker, MMR, the prompt and `/search` as chunks do today. Off by default. The eval can run it and records it.
- **out (explicit):** the eval run and its row in the results log (6.8.a); parents bigger than today's chunk; children for the keyword leg;
  building children during ingestion (the `ingest` consumer is unchanged); tuning the child size on the golden dataset; changing `CHUNK_SIZE`,
  `CHUNK_OVERLAP` or re-ingesting the parents; client or `openapi.json` changes; a new dependency; making it the default.

Decided by the maintainer on 2026-12-19: textbook small children over expansion at search time; the parent is today's ~1000-character chunk.

## Acceptance criteria
- [ ] AC1 Given the setting off, when searching in any mode and combination, then the chunk ids equal those of `main`, also after children are built.
- [ ] AC2 Given the command, then every live chunk of a live document has at least one child (a short chunk is its own single child).
- [ ] AC3 Given the command run again, then nothing is embedded or written; given a replaced file, only its new chunks get children.
- [ ] AC4 Given it on, when a parent's child is nearest to the question, then that parent is returned once, however many of its children match.
- [ ] AC5 Given a returned parent, its text and its distance are the parent's own, so the "not found" limit (0.55) means what it meant.
- [ ] AC6 Given it on and a soft-deleted parent or document, then none of its children brings it back.
- [ ] AC7 Given it on and a live chunk without children, then the search is a 503 and the log names `--build-child-chunks`; no partial result.
- [ ] AC8 Given `hybrid`, then only the vector leg changes; the keyword leg ranks parents as before.
- [ ] AC9 `scores.json` and `baseline.json` keep their bytes; a run with the setting on records it, the child size and overlap.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| Chunk of at most `CHILD_CHUNK_SIZE` | one child with the same text | assumption |
| A piece that is only heading lines | no child; if that leaves none, the whole parent is the child | assumption |
| Fewer live parents than the pool | all of them | assumption |
| Self-query section | children are filtered to the section inside the ranking | assumption |
| Multi-query, HyDE | each query ranks through the same child search | assumption |
| Command stopped half way | finished parents stay; a rerun does the rest | assumption |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Where children are stored | a new table `chunk_children` with a `parent_id` to `chunks.id`; `chunks.parent_id` stays empty (plan, "Why a table") | **yes, at approval** |
| 2 | Child size and overlap | 300 and 50 characters | no |
| 3 | Index for the child search | none: exact, as the baseline search is (RAG-6.6 R0) | no |
