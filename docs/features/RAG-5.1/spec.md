# RAG-5.1 — LLM drafts the golden dataset

## Problem
Search quality cannot be measured: there is no list of questions with known right answers and known source passages.
Tasks 5.3 (recall@5, MRR), 5.4 (Ragas) and 5.6 (baseline run 0) all read such a list, and the 4.5 follow-up
("measure the distance limit on the golden dataset", ADR-123) has nothing to measure on.

## Goal / business value
Goal 2 (measured search quality) and non-negotiables P1 (the drafting model is the local `qwen3:8b`) and P2 (one fixed,
versioned dataset, never changed silently). Done when (scope breakdown): "Dataset file in the repo".

## Scope
- in: a command `python -m app.cli --draft-golden-dataset` that picks passages of the corpus, asks the local chat model for
  a question and an expected answer per passage, adds a few questions the docs cannot answer, and writes one JSON file.
- in: the committed draft `api/eval/golden_dataset.json`: 40 answerable cases + 6 not-answerable (46, inside the 30 to 50 range
  on either reading of the ticket), each answerable case with its expected answer and its source (file, heading path, verbatim excerpt).
- in: a schema that loads and validates the file, for 5.2 (review) and 5.3 (runner).
- **out (explicit):** the hand review (5.2: the file is marked `reviewed: false`), the eval runner and any score (5.3, 5.4),
  Langfuse (5.5), the baseline run (5.6), questions that need several files, any change to retrieval, chunking, prompt or settings,
  a new dependency, a chat or search API change.

## Acceptance criteria
- [x] AC1 Given the ingested-or-not corpus folder and Ollama up, when the command runs, then `api/eval/golden_dataset.json` exists with
      40 answerable and 6 not-answerable cases, and the command prints the counts and exits 0.
- [x] AC2 Every answerable case has a non-empty question, expected answer and 1 source whose `excerpt` is one unindented line of 80 to 300 characters found verbatim in both its file
      in the corpus and the chunk it was picked from, and whose `source_path` exists there; the 40 sources come from 40 different files.
- [x] AC3 Every not-answerable case has no source and the expected answer is the chat's `NOT_FOUND_TEXT`.
- [x] AC4 The file carries its meta: schema version, model name, seed, prompt version, corpus digest (sha256 over the sorted
      path + file hash pairs), `reviewed: false`.
- [x] AC5 With the same seed and corpus the same passages are picked (the model's wording may differ; stated in the file).
- [x] AC6 If the output file exists the command refuses and exits 1, unless `--force`; nothing is written on any failure (P2).
- [x] AC7 Ollama down, a missing corpus, or a model reply that is not valid after 3 tries for a passage: one line on stderr, exit 1, no file.
- [x] AC8 Nothing goes outside this machine and no question or passage is logged (P1, D8).
- [x] AC9 A unit test loads the committed file with the schema (counts, unique ids, source rules) and needs no corpus or Ollama.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| Chunk shorter than 300 characters, or code-only | not eligible; another chunk of the file is tried, else another file | plan |
| A file with no eligible chunk | skipped | plan |
| Model returns a question that repeats the passage's first line | rejected, retried (up to 3 tries) | plan |
| Fewer than 40 files give a valid case | exit 1, no file | plan |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Does "30–50 plus a few" mean 30–50 in all? | 40 + 6 = 46, which fits both readings | no |
| 2 | Source identity: chunk id or file + headings + excerpt? | file + headings + excerpt: chunk ids and `chunk_index` change on every re-ingest or chunking change (ADR-121, Phase 6); 5.3 matches a retrieved chunk by excerpt containment | no |
| 3 | Where do the file and the code live? | `api/eval/` for data; `app/cli/draft_golden_dataset.py`, `app/services/eval/`, `app/schemas/eval/` for code (new feature folder, ADR-119 rule 5) | confirm |
| 4 | May excerpts of the NestJS docs be committed? | Yes: short excerpts, upstream `LICENSE` is in the corpus folder; the public repo already names the source (ADR-114) | check the licence text in R4 |
