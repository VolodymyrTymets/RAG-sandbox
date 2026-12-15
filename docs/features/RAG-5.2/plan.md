# RAG-5.2 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr - 2026-12-15

Pattern followed: `api/app/cli/draft_golden_dataset.py` + `api/app/services/eval/golden_dataset_file.py` (one module per command, a service class
with static methods, no file I/O in schemas; `PassagePicker.corpus_digest` is reused). A read-only check command with exit codes follows
`--export-openapi --check` (`app/cli/export_openapi.py`).
New pattern: none. Branch: `feat/RAG-5.2-review-golden-dataset`.

## Contract changes
- boundary: CLI flag `--review-golden-dataset` (additive). No new option: the dataset is always `GOLDEN_DATASET_PATH`, the corpus is `Settings.corpus_dir`. No HTTP change.
- data: `api/eval/golden_dataset.json` changes by hand in R3 (cases fixed or removed, `reviewed: true`). Schema unchanged (v1). Rollback: `git revert` of the data commit.
- generated output: none (`openapi.json` untouched; `test_openapi_stale` must still pass).

## Requirements (ordered, each independently verifiable)

### R1 — Review service (S)
- files: `api/app/services/eval/dataset_reviewer.py` (new, with the two result dataclasses: class `DatasetReviewer`, static methods `check(dataset, corpus_dir) -> ReviewReport` and
  `render(report) -> str`; per case: source file exists, excerpt verbatim in file, AND found (trailing spaces trimmed) in a chunk of that file cut by `MarkdownChunker` with the `Settings` size and overlap, the ADR-127 rule 5.3 matches by; the section passage cut to 40 lines; corpus digest compared with `meta.corpus_digest`).
  `CaseReview` and `ReviewReport` are `@dataclass(frozen=True)` in the same module, as `Passage` in `passage_picker.py` (api-service-classes rule 5); no new schema file.
- layer: service, schema.
- test: `api/tests/unit/test_dataset_reviewer.py` with a tmp corpus: a good case shows its passage; missing file and missing excerpt are `PROBLEM`;
  a not-answerable case shows no passage; an excerpt in the file but in no chunk is `PROBLEM`; a changed corpus gives the digest warning; excerpt twice shows the first; passage cut at 40 lines.
- executed how: the unit test, then `ruff check`, `ruff format --check`, `mypy` from the command map.
- risk: none.

### R2 — Command (S)
- files: `api/app/cli/review_golden_dataset.py` (new: `review_golden_dataset(settings, path)` takes the dataset path as a parameter like `draft_golden_dataset(settings, out)`, `main()` passes `GOLDEN_DATASET_PATH`, so tests use a tmp file; prints the sheet to stdout; `GoldenDatasetError` or a missing corpus folder is one stderr line, exit 1, nothing on stdout; exit 1 on PROBLEM or WARNING),
  `api/app/cli/__init__.py` (change: the flag in the mutually exclusive group; `--out/--seed/--force/--check` rejected with it (`--path` is not: its default is a real path used by `--export-openapi`, and it is left alone); as the existing guard does; docstring lists the command).
- layer: CLI.
- test: `api/tests/unit/test_cli_review_golden_dataset.py` — exit 0 and one section per case on a clean tmp corpus; exit 1 with PROBLEM; a changed tmp corpus gives exit 1 with the WARNING as the first line (AC4); a missing `corpus_dir` gives exit 1, one stderr line, empty stdout (AC5); exit 1 on a bad file with empty stdout (AC5); nothing is written in the tmp tree (AC1); the model/embeddings factories are never called (AC6).
- executed how: new tests, lint, format, mypy; then the real run `uv --directory api run python -m app.cli --review-golden-dataset > <scratchpad>/sheet.md` against the committed draft and the real corpus: 46 sections, exit code and PROBLEM count recorded.
- risk: the real corpus is git-ignored; it must be present (`fetch-corpus.sh`) at the pinned commit, or AC4 fires. Cheapest check: run R2's real command first.

### R3 — The human review (data, M for the human, none for the agent)
- files: `api/eval/golden_dataset.json` (change, by the human: fix or remove cases, set `meta.reviewed` true), `docs/features/RAG-5.2/review.md` (new: one line per changed or dropped case with the reason; counts before and after; written with the human's decisions, not mine).
- layer: data.
- test: `api/tests/unit/test_golden_dataset_file.py` is the test that reads the committed file, and it pins the draft: exactly 40 answerable and 6 not-answerable, 40 distinct source files, `meta.reviewed is False`. After the review these assertions change, only in R3 and only as listed (B3: a human approves this in the PR, the line carries `WHY: RAG-5.2 hand review`):
  `reviewed is True` (replaces `is False`); `len(cases) == ANSWERABLE + NOT_ANSWERABLE` in `test_the_committed_file_loads_with_the_schema` becomes `len(cases) == len(answerable) + len(not_answerable)` (the two kinds still add up to all cases); at least 30 answerable and at least 3 not-answerable (replaces the exact 40 and 6); ids unique (unchanged), never renumbered; answerable source paths stay distinct (`len({paths}) == len(answerable)`, unchanged; if the human puts two cases on one file, that is its own listed change with its own `WHY` line and PR approval). The source rules (one source, excerpt length, kind matches `answerable`) are not touched.
- executed how: the review command again: no PROBLEM, no WARNING, exit 0; then the unit tests. The agent edits nothing in the JSON; an edit of `reviewed` is the human's.
- risk: the human removes so many cases that fewer than 30 remain: stop and report, extra cases are another PR (B4).

## Docs to update in this PR
- [ ] docs/features/RAG-5.2/spec.md (acceptance criteria checked off)
- [ ] docs/features/RAG-5.2/review.md (R3)
- [ ] docs/ARCHITECTURE.md — section 7 "Golden dataset": one line for the review command and "reviewed by hand" once done; "Planned" unchanged
- [ ] docs/DOMAIN_GLOSSARY.md — Golden dataset row: `reviewed: true` after 5.2; new term "Review sheet" (the command's output, not stored)
- [ ] E2: `.claude/rules/api-project-structure.md` describes `eval/` as drafting only; filed in the PR body (that path needs a human edit, C3)
- [ ] docs/decisions/ADR-127 — a "Status note" line that 5.2 reviewed the file; no new ADR (no new pattern, schema unchanged)

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| Corpus folder absent or at another commit | AC4 warning; the review is not comparable (P2) | already checked at the gate: `corpus_digest` of the local corpus equals `meta.corpus_digest` |
| The hand review shrinks the set under 30 answerable cases | 5.3 baseline weak | the sheet's counts before the human starts |
| A fix by the human changes an excerpt so the 5.3 containment rule breaks (ADR-127) | silent miss in recall | R3 re-run of the command checks every excerpt is verbatim in its file |

## Assumptions
- The human reviews and decides; I write only the aid, the tests and the docs, and I never flip `reviewed`.
- Sheet goes to stdout and is not committed. Estimate: R1 S, R2 S, R3 M (the human's time). `.claude/rules` is untouched.
