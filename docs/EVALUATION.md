# Evaluation

> What we measure, how to run it, and the log of every run. Update the log in the same PR as any change that can move a score (rule E1, P2).

Goal 2 of `docs/BUSINESS_MODEL.md`: every technique is compared with the baseline, one change per run. Nothing here judges a number: run 0, the frozen baseline, is task 5.6.

## How to run
```
uv --directory api run pytest tests/eval -q
```
Needs Docker, Ollama on the host with `bge-m3`, and the corpus folder (`./fetch-corpus.sh`). About 9 minutes: the test starts its own pgvector database, ingests the 193 files, and asks the real search for the top 5 chunks of each question. It prints a line per phase and then the report; add `--junitxml=<file>` to get the scores as test properties. Details and failures: `docs/RUNBOOK.md` "Scoring retrieval"; decisions: ADR-127 (dataset), ADR-128 (metrics), ADR-129 (the `eval` test level).

## Input
`api/eval/golden_dataset.json`: 46 cases, 40 answerable and 6 not answerable, drafted by `qwen3:8b` and reviewed by hand (`reviewed: true`). An answerable case has one source: a file and one line of text (the excerpt). The 6 not-answerable cases are not searched. Corpus: the NestJS docs, 193 files, digest `74f4474ddc44…`. The test fails if the dataset is not reviewed or the corpus digest differs.

## Metrics in use (retrieval)
A retrieved chunk is **right** when it has the case's `source_path` and its text contains the excerpt (trailing spaces of each line trimmed). The search is read raw: `RETRIEVAL_MAX_DISTANCE` is not applied. k is 5, fixed in code.

| Metric | Definition | Range | Reads as |
|--------|------------|-------|----------|
| recall@5 | answerable cases with a right chunk in the top 5 / answerable cases | 0 to 1 | how often the source is found at all |
| MRR@5 | mean of 1 / rank of the first right chunk, 0 for a miss | 0 to 1 | how high the source ranks; 1 means always first |
| precision@5 | mean over cases of (right chunks among the 5 / 5) | 0 to about 0.2 | how much of the top 5 is the source; with one source per case it is recall@5 / 5 unless a neighbour holds the same excerpt too |

Precision@5 is reported beside the other two and does not replace them (ADR-128). While no case has two right chunks in its top 5, it carries no information that recall@5 does not.

## Metrics planned, not built
| Metric | Task | Notes |
|--------|------|-------|
| faithfulness, answer relevance, context precision (Ragas, local model) | 5.4 | scores of the chat's answers; context precision is the LLM-judged cousin of precision@5 |
| p95 latency, traces | 5.5 | Langfuse running locally |
| share of not-answerable questions the chat refuses | not planned | different measure (P3); proposed as its own ticket |

## Settings that make runs comparable
Printed at the top of each report: k, `CHUNK_SIZE`/`CHUNK_OVERLAP`, embedding model and address, stored documents and chunks, corpus digest. Change one of these, the dataset, or the metric definitions, and the next row of the log is a new baseline, not a comparison (P2, ADR-127).

## Log of runs
Newest first. A run goes here when the code or a setting that can move a score changed, or when the scores are quoted somewhere. Add the commit, the numbers copied from the report, and one line on what changed since the row below.

| # | Date | Commit | Chunk size / overlap | Chunks | recall@5 | MRR@5 | precision@5 | Misses | Time | What changed |
|---|------|--------|----------------------|--------|----------|-------|-------------|--------|------|--------------|
| 4 | 2026-12-15 | `faa2473` | 1000 / 200 | 6489 | 0.8000 (32/40) | 0.6875 | 0.1600 | 8 | 8m36s | precision@5 added to the report; retrieval unchanged |
| 3 | 2026-12-15 | `41d191b` | 1000 / 200 | 6489 | 0.8000 (32/40) | 0.6875 | n/a | 8 | 8m42s | dataset check moved before the ingestion; same numbers |
| 2 | 2026-12-15 | `37f8650` | 1000 / 200 | 6489 | 0.8000 (32/40) | 0.6875 | n/a | 8 | 8m45s | repeat of run 1: identical numbers and misses |
| 1 | 2026-12-15 | `37f8650` | 1000 / 200 | 6489 | 0.8000 (32/40) | 0.6875 | n/a | 8 | 8m38s | first run of the eval test (RAG-5.3) |

All four: embeddings `bge-m3` (Ollama, `localhost:11434`), 193 documents, 40 scored cases, 6 left out, corpus digest `74f4474ddc44`, raw retrieval.

## Latest result: questions not found in the top 5 (run 4)
| Case | Kind | Question |
|------|------|----------|
| q005 | factual | What happens when a response does not conform to its expected schema in a NestJS application? |
| q017 | how-to | How can you create a new type that includes only specific properties from an existing type in NestJS GraphQL? |
| q020 | how-to | How can a client-side application receive real-time updates from a NestJS server using Server-Sent Events? |
| q022 | how-to | How does the `@Resource()` decorator define a fixed URI for a resource in a NestJS application? |
| q028 | how-to | How can a developer access the underlying driver instance in NestJS when using RabbitMQ? |
| q030 | how-to | When should a developer choose to migrate all routes at once during a Fastify to NestJS migration? |
| q039 | how-to | How can a guard be applied to a WebSocket gateway in NestJS? |
| q040 | how-to | How can a developer apply a pipe to all WebSocket gateways in a NestJS application? |

Seven of the eight are how-to questions, and the same eight missed in every run. This is a count, not a diagnosis: no cause has been looked into, and this is not run 0.

## Limits to keep in mind
- One source and one excerpt line per case: a question answered by another chunk of the docs than the labelled one counts as a miss.
- The test sets no score floor, so a worse search still passes until 5.6 adds one from run 0.
- The questions and expected answers were drafted by an 8B local model; the review (5.2) kept all 46, but weak questions may remain (ADR-127).
- Raw retrieval can overstate what the chat answers: a hit can be a question the chat still refuses with "not found in the docs".
