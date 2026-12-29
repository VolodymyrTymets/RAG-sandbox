# RAG-7.5 — A `Prompt` value with a name and a version

## Problem
The app has about a dozen prompts, kept as plain strings in the classes that use them. Only two (contexts, entity extraction) carry a version, an `int` folded into a cache key and recorded in `scores.json`; the golden dataset has its own string `"v1"`. The chat answer prompt, the grader, the reformulator, the rewrite, HyDE, multi-query, self-query, the summary, the memory extractor and the question-entities prompt have none. A reworded prompt can therefore move a score without `scores.json` saying so (P2).

## Goal / business value
Goal 2 (measured search quality, runs stay comparable): a prompt change shows up in the run's settings and starts a new series. Goal 1: one small, readable pattern instead of a library that hides it (no prompt manager; the decision is in ADR-154).

## Scope
- in: a frozen `Prompt(name, version, template)` dataclass in the new package `api/app/prompt/`; every prompt template and every wording literal that reaches a model moved there, as `Prompt` values, so the classes that use them keep only the code that assembles them; a test that pins every template to its `(name, version)` and every rendered text to its hash; the versions of the prompts a run used in `RunSettings`, omitted while all are at 1.
- **out (explicit):** the six unanswerable topics of the drafter (inputs of the frozen dataset, P2) and the `"ping"` health probe of the model (not wording a user's answer depends on); moving prompts out of code or into Langfuse (rejected, ADR-154); moving the assembly code (`render`, `listing`, `build_prompt`) out of its classes; changing any wording (byte-identical, proved by hash); the golden dataset's `prompt_version: "v1"` (frozen, P2); renaming `context_prompt` and `graph_prompt` in `scores.json`; a prompt registry or a loader; i18n.

## Acceptance criteria
- [ ] AC1 Given any prompt of the list in plan.md, when it is rendered with fixed inputs, then the text the model receives is byte-identical to the text on `main` before this ticket (proved by hashes of the rendered text, captured before the move and not changed by it).
- [ ] AC2 Given a prompt's wording is edited without bumping its version, when the unit tests run, then one fails and names the prompt. Template hashes are keyed by `(name, version)` and rows are only added, so rewording at the same version, or a bump with no new row, fails; the rendered-text pins cover wording that sits in assembly code.
- [ ] AC3 Given a run at run 0's settings, when `RunSettings` is serialised, then the JSON has no new key and `baseline.json`, `scores.json` and `test_committed_scores.py` are unchanged.
- [ ] AC4 Given a prompt at version 2, when a run is recorded, then `scores.json` holds its name and version; compared with the run before it, it is refused as not comparable unless the run carries `EVAL_NEW_BASELINE`, which starts a new series.
- [ ] AC5 `ContextCache` and `EntityCache` keys are unchanged, so the git-ignored caches stay valid.
- [ ] AC7 Given the repo after the change, when `test_no_wording_outside_app_prompt` runs (it parses every module of `app/` outside `app/prompt/` with `ast` and compares string constants, including the literal segments of f-strings, with the pinned templates), then it finds none, and `app/prompt/` imports nothing from `app.services`, `app.graph` or `app.routers`.
- [ ] AC6 Lint, typecheck, format and unit tests pass. Existing tests change only in what they reference (an import, or `CHUNK_GRADER` for `ChunkGrader.PROMPT`); no assertion is weakened or removed (B3).

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| A template has a placeholder the caller does not pass | `KeyError` from `str.format`, as today | assumption |
| Version 0, negative, or an empty or non-kebab name | `ValueError` at import | assumption |
| Two prompts with the same name | the discovery test fails | assumption |
| `RunSettings.prompts` holds a version of 1 | refused (only versions >= 2 are recorded) | gate, 2026-12-29 |
| A prompt built from parts | one named `Prompt` per part, each with its own version | gate, 2026-12-29 |
| A prompt used only with a technique on (grader, HyDE...) | recorded only when that technique is on | assumption |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Record all versions in `scores.json`, or only those not at 1? | Only those not at 1 (like `num_ctx`): run 0's bytes stay and a bump is visible. Recorded only for the prompts a full run uses, see plan R4 | **yes: please confirm** |
| 2 | Keep `PROMPT_VERSION` in `context_writer.py` and `entity_extractor.py`? | Yes, defined from the `Prompt`, so imports and cache keys do not move | no |
| 4 | Flat modules or feature folders inside `app/prompt/`? | Flat modules by area (`chat`, `retrieval`, `embedding`, `memory`, `eval`): about 20 short texts do not need folders; recorded as an exception to the feature-folder rule, like `app/graph/` | yes |
| 5 | Old class attributes (`ChunkGrader.PROMPT`...)? | Removed; the 5 tests that read them change their reference (maintainer, 2026-12-29) | no |
| 6 | Which literals move? | Templates, retry text, rejection reasons, empty-list placeholders, conversation labels; not the topics or the probe (maintainer, 2026-12-29) | no |
| 3 | `{placeholder}` (`str.format`) or Langfuse's `{{x}}`? | `str.format`, as now: no wording change | no |
