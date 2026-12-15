# RAG-5.1 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr - 2026-12-15

Pattern followed: `api/app/cli/consume_documents.py` (a CLI command that builds a LangChain client: it runs `forbid_cloud_tracing`
before any client exists, P1; factories passed in for tests) + `api/app/cli/publish_corpus.py` and
`api/app/services/embedding/corpus_publisher.py` (one module per command, a service that walks the corpus). The model comes from
`app/core/llm.py`; `chunking.MarkdownChunker` cuts the files.
New: a feature folder `eval` (rule 5 of `api-project-structure.md` allows it, no ADR for the folder). One ADR for the dataset format
(ADR-127, which also records the matching rule: containment of a one-line excerpt), because it is a persisted format that 5.2, 5.3 and 5.4 depend on. Branch: `feat/RAG-5.1-golden-dataset-draft`.

## Contract changes
- boundary: CLI flags `--draft-golden-dataset`, `--seed N` (default 20261215), `--out PATH` (default `api/eval/golden_dataset.json`), `--force`.
  Additive. No HTTP change.
- data: new file `api/eval/golden_dataset.json`: `{meta, cases[]}`; case = `{id, kind, question, answerable, expected_answer,
  sources:[{source_path, headings, excerpt}]}`. No database change, no migration. Rollback: delete the file.
- internal: `create_chat_model(settings, *, temperature=None)` gets one optional argument (draft runs use 0); default behaviour unchanged.
- generated output: none (`openapi.json` is untouched; `test_openapi_stale` must still pass).

## Requirements (ordered, each independently verifiable)

### R1 — Dataset schema and loader (S)
- files: `api/app/schemas/eval/__init__.py`, `api/app/services/eval/__init__.py`, `api/app/models/eval/__init__.py` (new, docstring
  only: the layout test wants the same folders in all three packages; no model, so `app/models/__init__.py` is untouched),
  `api/app/services/eval/golden_dataset_file.py` (new: `load_golden_dataset(path)`; schemas do no file I/O, gate advisory 2026-12-15),
  `api/app/schemas/eval/golden_dataset.py` (new: `GoldenSource`, `GoldenCase`,
  `GoldenMeta`, `GoldenDataset`; validators: answerable iff 1 source; unique ids; not-answerable has
  none), `api/tests/unit/test_feature_layout.py` (change: `FEATURES` + `eval`), `.claude/rules/api-project-structure.md` (change: table row;
  the path is under `.claude/`, so this edit is confirmed by the human when it is made, C3).
- layer: schema.
- test: `api/tests/unit/test_golden_dataset_schema.py` — failing first: an answerable case with 0 sources, a not-answerable one with 1, a
  duplicate id, an empty question are each rejected; a valid file round-trips.
- executed how: `uv --directory api run pytest tests/unit/test_golden_dataset_schema.py tests/unit/test_feature_layout.py`, then lint,
  `ruff format --check` and `mypy` from the command map.
- risk: none.

### R2 — Passage picker (M)
- files: `api/app/services/embedding/corpus_publisher.py` (change, a named extraction: `list_corpus` becomes a module-level
  function `list_corpus_files(corpus_dir)` that the method calls, same rules and errors, so the picker does not copy them; its existing
  tests in `test_corpus_publisher.py` pass unchanged and are the check), `api/app/services/eval/passage_picker.py` (new: calls
  `list_corpus_files`, cuts with `MarkdownChunker(size, overlap)` from `Settings`, keeps chunks of at least 300 characters that are not code-only and hold an excerpt (below), picks
  N files and one chunk per file with `random.Random(seed)`; computes the corpus digest). Pure apart from reading files.
- excerpt rule: `MarkdownChunker` changes text (strips lines, joins with two spaces and a newline: measured by the gate on the real corpus,
  5797 of 6489 chunks are not substrings of their file). So the excerpt is ONE line of 80 to 300 characters, not indented, that is found
  verbatim in both the file text and the chunk's `content`; a chunk with no such line is not eligible. 5.3 matches a retrieved chunk by
  containment of this line.
- layer: service.
- test: `api/tests/unit/test_passage_picker.py` — same seed gives the same picks, another seed another; one chunk per file; a chunk under 300
  characters, a heading-only chunk, a code-only chunk (a fenced block and nothing else) and a chunk with no excerpt are never picked;
  the excerpt is in both the file text and `ChunkDraft.content`, using a fixture with an indented list and a multi-line section; fewer eligible files than asked raises `NotEnoughPassagesError`.
- executed how: the unit test, then a one-off run on the real corpus printing the 40 picked paths (scratchpad, not committed).
- risk: eligibility rules decide dataset quality. Cheapest check: print the 40 picks and read them before R3.

### R3 — Drafter service and command (L)
- files: `api/app/services/eval/dataset_drafter.py` (new: prompt text with `PROMPT_VERSION`, calls the model through a small
  `QuestionModel` protocol, structured reply `{question, answer}`, 3 tries, rejects a question that copies the passage's first line or an
  empty answer; the not-answerable questions: 3 NestJS-adjacent and 3 off-topic, written by the model from a fixed instruction
  and marked `kind` `out-of-docs` / `off-topic`), `api/app/cli/draft_golden_dataset.py` (new: wiring; calls `forbid_cloud_tracing(os.environ)` before `model_factory`, and a
  `CloudTracingError` is one stderr line, exit 1, no file, as in `consume_documents.py`; refuses an existing file unless
  `--force`, writes only after all cases are valid, atomic write via temp file + rename), `api/app/cli/__init__.py` (change: flags; the `--out` default is built from the module path like `export_openapi.OPENAPI_PATH`,
  never a path relative to the working directory, which is `api/` under `uv --directory`;
  `model_factory` parameter like `embeddings_factory`), `api/app/core/llm.py` (change: `temperature`), `api/tests/unit/test_llm.py` (change: one test).
- layer: service, CLI.
- test: `api/tests/unit/test_dataset_drafter.py` and `test_cli_draft_golden_dataset.py` with a fake model: counts 40 + 6; bad reply
  retried then success; 3 bad replies exit 1 with no file; existing file refused (AC6) and overwritten with `--force`; Ollama error
  exit 1, and a missing corpus folder exit 1 with one stderr line and no file (AC7); with `LANGSMITH_TRACING=true` it exits 1, writes no file and
  never calls the model factory (AC8); excerpt is a substring of the file text (AC2); no question text in captured logs (AC8); `NOT_FOUND_TEXT` as answer (AC3).
- executed how: the new tests, lint, `ruff format --check` and `mypy` from the command map; then `--help` shows the flags. The real run is R4.
- risk: structured output of `qwen3:8b` through `langchain-ollama` (D4: verify the API with Context7 before writing; do not assume
  `with_structured_output` options). Cheapest experiment: 5 passages by hand in the scratchpad before the service is written.

### R4 — Draft the real dataset and record it (M)
- files: `api/eval/golden_dataset.json` (new, generated), `docs/features/RAG-5.1/verification.md` (new: command, output, counts, the
  model and seed, 5 sampled cases quoted, time and `docker stats`/Ollama memory note).
- behaviour: Ollama running with `qwen3:8b`; corpus present (193 files); `uv --directory api run python -m app.cli --draft-golden-dataset`.
  Then run it again to `--out` in the scratchpad: the picked source paths are identical (AC5). Run once with Ollama stopped: exit 1, no file (AC7).
  Not-answerable check: with the stack up and the corpus ingested, `POST /api/v1/search` with `top_k` 1 for each of the 6 questions; the
  nearest distance goes into verification.md next to `RETRIEVAL_MAX_DISTANCE` 0.55 (a distance over 0.55 is expected for an off-topic one,
  not for the 3 NestJS-adjacent ones; no setting is changed). Then lint, `ruff format --check`, `mypy` and the unit tests once more.
  Read the upstream `LICENSE` in the corpus folder and record its name in the verification file (open question 4).
- test: `api/tests/unit/test_golden_dataset_file.py` — loads the committed file with the schema, 40 + 6, unique ids, `reviewed` false, every
  not-answerable answer equal to `NOT_FOUND_TEXT` (imported in this test, never in the schema module, which imports nothing from `services/`),
  no source outside `source_path` form `*.md` (AC9; needs no corpus).
- gate: if the model cannot give valid cases for 40 files, stop and report (B4); do not lower the count or loosen checks (B3).
- risk: drafts will contain weak questions; that is expected, 5.2 reviews them by hand. Not fixed here.

### R5 — Docs (S)
- files: `docs/decisions/ADR-127-golden-dataset-format.md` (new), `docs/ARCHITECTURE.md` (repo layout row `api/eval/`, a CLI line in
  Ingestion/Planned, drop "golden dataset" from Planned only if it names it), `docs/DOMAIN_GLOSSARY.md` (Golden dataset: now exists, Case, Excerpt;
  Baseline stays planned), `docs/RUNBOOK.md` (the command, the Ollama need), the spec's criteria checked off.
- test: none. executed how: the RUNBOOK command is the one R4 ran.

## Docs to update in this PR
- [ ] docs/features/RAG-5.1/spec.md (criteria checked off) and verification.md
- [ ] docs/ARCHITECTURE.md — repo layout (`api/eval/`, `eval` feature folder), flow note
- [ ] docs/DOMAIN_GLOSSARY.md — Golden dataset (changes from planned), Case
- [ ] docs/RUNBOOK.md — the draft command
- [ ] docs/decisions/ADR-127 — dataset format: source = file + headings + excerpt, not chunk id
- [ ] `.claude/rules/api-project-structure.md` — `eval/` row

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| `qwen3:8b` writes questions that copy the passage's words, so retrieval looks better than it is | the baseline is inflated and techniques look worse in comparison (goal 2) | prompt asks for other words; overlap check on the first line; the 5 questions read by hand before the full run; 5.2 reviews all |
| Not-answerable questions are in fact covered by some file | the "not found" cases are wrong, ADR-123's limit is misjudged | each is checked against `/search` distances in verification.md; 5.2 confirms by hand |
| Re-drafting later changes the file under 5.3 and 5.6 | scores stop being comparable (P2) | refuse an existing file without `--force`; meta holds model, seed, prompt version, corpus digest; ADR-127 says the reviewed file is only changed by a PR of its own |

## Assumptions
- Spec open questions 1, 2 and 4 as answered there; question 3 (folder names) is confirmed at approval.
- `qwen3:8b` is already pulled on the host (ADR-108); no new model or service, no new dependency (C2). Memory (P4): the chat model only, one
  request at a time.
- The corpus is the 193 files of ADR-114; Postgres, Kafka and the API stack are not needed to draft, only for the `/search` check in R4.
- Size M overall, under a day; R3 is the large one.
