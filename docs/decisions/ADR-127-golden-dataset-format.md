# ADR-127 — The golden dataset is one JSON file, and a source is a file, a heading path and one line

- **Date:** 2026-12-15
- **Status:** accepted
- **Deciders:** maintainer
- **Ticket:** RAG-5.1

## Context
Tasks 5.2 to 5.6 read a fixed list of questions with expected answers and the passage each answer comes from. It must be comparable
between runs (P2) and drafted locally (P1). Chunk ids and `chunk_index` are not stable: every re-ingest of a changed file (ADR-121) and every
chunking change (Phase 6) replaces them. `MarkdownChunker` also rewrites text: it strips lines and joins them with two spaces and a newline, so a
multi-line span of a file is usually not found in its chunk (the analyze gate measured 5797 of 6489 chunks that are not substrings of their file).

## Decision
- **File:** `api/eval/golden_dataset.json`, `{meta, cases[]}`, pretty-printed, one commit per change. Schema: `app/schemas/eval/golden_dataset.py`.
- **Case:** `id` (`q001`...), `kind` (`factual`, `how-to`, `concept`, `out-of-docs`, `off-topic`), `question`, `answerable`, `expected_answer`, `sources`.
  An answerable case has exactly one source; a not-answerable case has none and expects the chat's `NOT_FOUND_TEXT` ("not found in the docs").
- **Source:** `source_path`, `headings`, and `excerpt`: ONE unindented prose line of 80 to 300 characters that is in the file and in the chunk it was picked
  from. **Matching rule for 5.3:** a retrieved chunk is right when it has the same `source_path` and its text contains the excerpt (after trimming the trailing spaces the chunker adds to a line). The 200-character overlap can put one excerpt in two neighbouring chunks (3 of the 40 today: q007, q013, q018); 5.3 must decide how to count that (the first match counts for MRR) and write it down.
- **Meta:** schema version, chat model, seed, prompt version, corpus digest (sha256 of the sorted `path:sha256` lines), `reviewed`.
- **Drafting:** `python -m app.cli --draft-golden-dataset`, the local `qwen3:8b` at temperature 0, 40 passages from 40 files chosen by a seeded hash order, plus 6 fixed
  topics for questions the docs cannot answer (3 `out-of-docs`, 3 `off-topic`). It refuses to replace an existing file without `--force`.
- **Frozen:** once 5.6 records run 0, the file changes only in a PR of its own that says why; a changed file is a new baseline.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| Chunk id or `chunk_index` as the source | changes on every re-ingest or chunking change; 5.3 could not compare runs |
| The whole chunk text as the source | fixes the dataset to one chunking; Phase 6 changes the chunks |
| A multi-line excerpt | the chunker rewrites line breaks, so it is mostly not found in the chunk |
| A cloud model to draft | P1 |
| JSON Lines | meta needs a place; a pretty-printed JSON object reads better in a review diff (5.2) |

## Consequences
- Positive: one file, validated by a schema, comparable across chunking changes; the draft says how it was made.
- Accepted cost: an 8B model writes some weak questions (for example one that does not stand alone). 5.2 reviews all 46 by hand; `reviewed` stays false until then.
- Accepted cost: the excerpt is the first eligible line of the chunk, and the model is shown the whole chunk, so a question may be about another part of the chunk (q031 is). Under today's chunking this scores the same; if chunking changes the excerpt may no longer sit with the answer. 5.2 checks that each excerpt supports its answer.
- Accepted cost: one passage and one source per question, so no multi-file questions.
- Accepted cost: the drafting wording is not bit-identical between runs; the picked passages are.
- Memory (P4): no new service or model.

## Status note (RAG-5.2, 2026-12-15)
The hand review kept all 46 drafted cases; `meta.reviewed` is `true`. The review sheet command (`--review-golden-dataset`) checks the matching rule above (excerpt in the file and in a chunk of it) on every source. No format change.

## Revisit when
5.2 shows most drafts unusable, or Phase 6 needs questions that span several chunks.
