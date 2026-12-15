# RAG-5.3 — Eval runner: retrieval metrics (recall@5, MRR)

## Problem
The search (`RetrievalService`, RAG-3.6) and the reviewed golden dataset (5.1, 5.2) exist, but nothing says how good the search is. There is no number to compare a technique of Phase 6 against.

## Goal / business value
Goal 2, "measured search quality: every technique is compared with the baseline". The scores are an input of run 0 (5.6), so the definitions are frozen with it (P2). Goal 1: the metric code stays short and readable, no evaluation library.
The runner is a pytest eval test, not a CLI command (decision of the maintainer at plan approval), so a GitHub Action can run it later with one `pytest` call.

## Scope
- in: an eval test, `uv --directory api run pytest tests/eval`, that starts its own pgvector container, ingests the corpus into it with the real embedding model through the existing ingestion service, asks the real search for the top 5 chunks of every answerable golden case, and prints recall@5, MRR@5 and precision@5 with the settings they were measured under.
- in: a new test level `eval` (`tests/eval/`), collected only when the command line names a path in it.
- in: the rule for "a retrieved chunk is right" (ADR-127: same `source_path`, chunk contains the excerpt) in one place, shared with the review command (5.2).
- in: how the 3 excerpts that sit in two neighbouring chunks are counted, written down in an ADR.
- **out (explicit):** a CLI command, Ragas and answer scores (5.4), Langfuse (5.5), a results log or run 0 (5.6), a quality floor (a minimum score), precision as a headline score (it is reported, ADR-128), the workflow file for GitHub Actions (T4), any change to retrieval, chunking, prompt, settings or the dataset, scoring the not-answerable cases, an HTTP route, a new dependency, a `k` other than 5.

## Acceptance criteria
- [x] AC1 Given Docker, Ollama with `bge-m3` and the corpus folder, when `pytest tests/eval` runs, then it prints k, chunk size and overlap, embedding model, corpus digest, the number of scored cases, recall@5, MRR@5, precision@5 and each missed case (id and question), and passes.
- [x] AC2 A case is a hit at rank r (1 to 5) when the r-th chunk has the case's `source_path` and its text contains the excerpt (trailing spaces of each line trimmed). Recall@5 is hits / answerable cases; MRR@5 is the mean of 1/r, with 0 for a miss. Precision@5 is the mean over cases of (right chunks among the 5 / 5).
- [x] AC3 When the excerpt is in two chunks of the top 5, the first one counts.
- [x] AC4 The 6 not-answerable cases are not searched and not in either score; the report says how many were left out.
- [x] AC5 The test fails (never skips) when: `meta.reviewed` is false, the corpus digest is not `meta.corpus_digest`, the corpus folder is missing, Docker or Ollama is unreachable, the stored documents are not the files of the corpus, or the dataset has no answerable case.
- [x] AC6 A plain `pytest`, `pytest tests`, `-m db`, `-m "not e2e"` and `-m "not db and not redis"` do not collect it. Only a command-line path into `tests/eval` does.
- [ ] AC7 It sets no quality floor, writes no file, calls no chat model, and refuses to start when a cloud tracing variable is on (P1).
- [x] AC8 The review command (5.2) finds sources by the same function and behaves as before (its tests are unchanged and pass).
- [x] AC9 The scores are also recorded as test properties, so a JUnit report carries them.
- [x] AC10 Two runs on the same corpus and settings print the same numbers.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| Excerpt in the right file but in a chunk that is not retrieved | miss | ADR-127 |
| Same text in another file | miss (`source_path` must be equal) | ADR-127 |
| Fewer than 5 chunks come back | rank is counted over what came back | rank is a position in the list |
| Every case is not answerable | nothing to score: the test fails | a mean of nothing is not 0 |
| `CHUNK_SIZE`, `CHUNK_OVERLAP` or the model differ from the defaults in `api/.env` | scored as set, and printed in the report so runs stay comparable | P2 |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Is MRR over the top 5 or over a longer list? | top 5 only ("MRR@5"), the same list recall@5 reads; a longer list is another run (P2) | no |
| 2 | Does a hit need the chunk to pass the chat's `RETRIEVAL_MAX_DISTANCE` (0.55, ADR-123)? | no: raw retrieval, like `POST /search`. A hit can then be a question the chat refuses | answered: accepted at plan approval 2026-12-15 |
| 3 | Are the not-answerable cases scored (share whose nearest chunk is over the limit)? | no, a different measure (P3); proposed as its own ticket | answered: accepted at plan approval 2026-12-15 |
| 4 | What fails the test? | only an invalid setup (AC5), no score floor: the maintainer chose this; 5.6 adds the floor from run 0 | answered |
| 5 | Which database? | its own pgvector container with an ingestion in the test: the maintainer chose this (clean, reproducible, ready for CI) | answered |
| 6 | The marker `eval` goes into `pyproject.toml` (an "ask first" path), and a row for it into the command map of `CLAUDE.md` | both edited in this PR; the `CLAUDE.md` row at the maintainer's explicit request after the plan approval | answered: accepted at plan approval 2026-12-15 |
| 7 | A fourth test level, `eval`, goes against `api-conventions.md` rule 6 (three levels); `e2e` does not fit because `-m e2e` would collect it (AC6) | accept the level; the rule files (`api-conventions` 6, `api-project-structure`, `testing-python` 20) were updated in this PR at the maintainer's explicit request | answered: accepted at plan approval 2026-12-15 |
