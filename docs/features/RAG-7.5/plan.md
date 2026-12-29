# RAG-7.5 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code. -->
Approved-by: Volodymyr · 2026-12-29 (re-signed)

Pattern followed: `api/app/services/embedding/context_writer.py` (`PROMPT_VERSION` next to the prompt, folded into `ContextCache.key`, recorded as `context_prompt` in `RunSettings`) and `num_ctx` in `app/schemas/eval/score_history.py` (a setting left out of the JSON at run 0's value). The package itself follows `app/graph/`, a top-level package not split by feature (`api-project-structure.md` rule 6). No library: ADR-154 records why not Langfuse.

## Layout (new package `api/app/prompt/`, imports nothing from `app.services`, `app.graph` or `app.routers`)
Rule for every prompt: **one `Prompt` per piece of wording; a prompt built from parts has one named `Prompt` per part** (each with its own version), and the code that assembles them stays in its class. Every template is the source string on `main`, verbatim (R2's rendered pins prove it). Source column = where it is on `main`.

| Module | `Prompt` constants (name) and their source on `main` |
|--------|-------|
| `__init__.py` | docstring only (rule 3) |
| `prompt.py` | the `Prompt` dataclass |
| `chat.py` | `NOT_FOUND_TEXT` (moved: `app/prompt` may not import `services`); `chat-answer-rules` (`_SYSTEM_RULES`), `chat-answer-context` (`"\n\nContext:\n{context}"`, once per message) and `chat-answer-chunk` (`"[{number}] {where}\n{content}"`, once per chunk), the last two inline in `chat_prompt.py` |
| `retrieval.py` | `query-rewrite` (`QueryRewriter.PROMPT`), `query-rewrite-summary` (`PROMPT_WITH_SUMMARY`, kept as its own template text), `rewrite-memory-rule` (`MEMORY_RULE`), `rewrite-memories-block`, `rewrite-summary-block`, `rewrite-conversation-block`, `rewrite-question-label`, `rewrite-followup-label` (the inline labels of `build_prompt_with_memories`), `conversation-turn` (`User:` / `Assistant:` lines), `multi-query`, `hyde-passage`, `self-query-section`, `chunk-grader`, `query-reformulator`, `question-entities` (each `PROMPT` of its class) |
| `embedding.py` | `entity-extract` (`EntityExtractor.PROMPT`), `context-write` (`_PROMPT` of `context_writer.py`) |
| `memory.py` | `summary-instructions` (`SummaryWriter.INSTRUCTIONS`), `summary-turns` (the rest of `SummaryWriter.PROMPT`), `summary-none` (`(none yet)`), `memory-extract-instructions` (`MemoryExtractor.INSTRUCTIONS`), `memory-extract-memories` (`MEMORIES`), `memory-extract-message` (`MESSAGE`), `memory-none` (`(none)`) |
| `eval.py` | `draft-answerable`, `draft-unanswerable` (the two drafter prompts), `draft-retry` (the retry line), and one `Prompt` per retry reason, five in all: the three returned by `_rejection` and two set in `draft_answerable` (`"the reply did not match the schema"`, `"the draft did not fit the case schema"`); R3 names them from the source. The six topics and `PROMPT_VERSION = "v1"` stay in `dataset_drafter.py` (frozen, P2) |

## The dataclass (`api/app/prompt/prompt.py`)
```python
@dataclass(frozen=True, slots=True)
class Prompt:
    name: str      # stable id, kebab-case: "chunk-grader"
    version: int   # >= 1; bump on ANY wording change
    template: str  # str.format placeholders, as today

    def __post_init__(self) -> None:  # ValueError: name not kebab-case, version < 1
        ...

    def format(self, **values: object) -> str:
        return self.template.format(**values)  # same call the tests make today
```
In `retrieval.py`: `CHUNK_GRADER = Prompt("chunk-grader", 1, "Question: {question}...")`. `ChunkGrader` imports it and calls `.format(...)`. Code that splits, replaces or joins a prompt uses `.template`, never the object (an f-string would send the `repr`).

## Contract changes
- boundary: none (no route, event or CLI change; `api/openapi.json` unchanged).
- data: `RunSettings` gains `prompts: dict[str, int] = {}` (literal default, added to `CONDITION_KEYS`, versions >= 1). `scores.json` and `baseline.json` stay byte-identical. `context_prompt` and `graph_prompt` stay and are not repeated.
- code: `NOT_FOUND_TEXT` moves to `app.prompt.chat`; its 14 importers (4 in `app/`, 10 test files, among them `tests/utils/eval/reviewing.py` and two in `tests/integration/http/`) change their import line only; `chat_prompt` does not re-export it (strict mypy). The class attributes `PROMPT`, `PROMPT_WITH_SUMMARY`, `INSTRUCTIONS`, `MEMORIES`, `MESSAGE`, `MEMORY_RULE` are removed; the tests that read them (`test_hypothetical_passage.py`, `test_query_expander.py`, `test_summary_writer.py`, `test_query_rewriter.py`, `test_memory_extractor.py`, and any other the type checker finds) change their reference, among them `prompt.startswith(MemoryExtractor.INSTRUCTIONS)` which reads `MEMORY_EXTRACT_INSTRUCTIONS.template`. `PROMPT_VERSION` in `context_writer.py` and `entity_extractor.py` stays as a name, read from the `Prompt`, so cache keys do not move.
- generated output: none.

## Requirements (ordered, each independently verifiable)

### R1 — `app/prompt/` and the dataclass (S)
- files: `app/prompt/__init__.py`, `app/prompt/prompt.py` (new), `tests/unit/test_prompt.py` (new), `tests/unit/test_feature_layout.py` (change: `app.prompt` has the module `prompt` and imports nothing from services, graph or routers; R3 extends the module set)
- layer: new top-level package, a deliberate exception like `app/graph/`
- test: valid prompt; version 0, empty or non-kebab name raise; `format` equals `str.format`; frozen.
- executed how: `uv --directory api run python -c` builds one and prints `format`.

### R2 — Pin the rendered text on main, before R3 (M)
- files: `tests/unit/test_prompt_wording.py` (new), `tests/unit/golden_prompts/` (new, text captured on `main` strings)
- test: one pin per **rendered case**: the final text the model receives for fixed inputs that reach each branch (where there is no `build_prompt`, the text a fake model receives, as `test_query_expander.py` does): `build_messages` (chunk with and without headings), `QueryRewriter.build_prompt` (plain, summary, memories, with and without turns, empty history), `MemoryExtractor.build_prompt` (with and without memories), `SummaryWriter` (with and without a summary), `ChunkGrader.render` (a chunk over 1200 characters), `SectionExtractor.listing` (a root section, `none`), `QueryReformulator`, the entity prompts with their caps, HyDE, multi-query, `ContextWriter`, the drafter prompts and retry. A rendered case is the proof of AC1 and the invariant of this ticket: **R3 may not change one hash.** After this ticket each pin is keyed by its case plus the versions of the parts it assembles, rows only added; the docstring says that a change to assembly code (`render`, `listing`, the `- {query}` bullets) bumps the version of the prompt it feeds. The retry text is pinned once per each of the five reasons.
- executed how: pytest passes on untouched code; a one-character edit to the answer prompt, a rewriter label and `ChunkGrader.render` each fails it (shown, reverted).

### R3 — Move every piece of wording into `app/prompt/`, no wording change (L)
- files (change): `chat_prompt.py`, `chunk_grader.py`, `query_reformulator.py`, `question_entities.py`, `hyde/passage.py`, `query_rewriter.py`, `self_query/extractor.py`, `multi_query/query_expander.py`, `summary_writer.py`, `summarizer.py` (reads `SUMMARY_INSTRUCTIONS.template` for `summary_allowance`, which counts its tokens), `memory_extractor.py`, `entity_extractor.py`, `context_writer.py`, `dataset_drafter.py`, the 14 `NOT_FOUND_TEXT` importers and the tests named above. New: `app/prompt/{chat,retrieval,embedding,memory,eval}.py`. The assembly code stays.
- layer: services, graph, core
- test: R2's rendered pins pass **unchanged**; template pins added now, keyed `(name, version)` -> sha256 of the template: rows are only added, never edited, so rewording at the same version fails and a bump needs a new row (docstring says so, B3); the string `summary_allowance` receives equals the one on `main`; a discovery test walks `app.prompt` only, collects every `Prompt`, dedupes by identity and asserts names are unique and equal the table's; `test_no_wording_outside_app_prompt` (AC7): parse every module of `app/` outside `app/prompt/` with `ast` and compare string constants, including the literal segments of f-strings between placeholders, against the pinned templates split at their placeholders (so `"...{context}"` matches the segment `"\n\nContext:\n"`); segments of at least 20 characters are compared as such, and the shorter ones are an explicit list: `(none)`, `(none yet)`, `User:`, `Assistant:`, `\n\nContext:\n`, `Conversation:\n`, `Follow-up question`, `Question`; both `PROMPT_VERSION` equal 1; one real `ContextCache.key` and one `EntityCache.key` equal the values computed on `main` (AC5).
- executed how: (1) run the AC7 test on the pre-move code and show it failing for every moved text, then passing; (2) a script with `uv --directory api run python`, against local Ollama with `qwen3:8b`, builds each converted class (`from_settings` with its setting on; `ContextWriter` and the entity extractors directly) and records the prompt sent and the reply, including the rewrite with turns, a summary and a memory; (3) `docker compose up -d --build`, then a one-off `api` container with `CHAT_QUERY_REWRITE=true` set by `docker compose run -d --rm --no-deps -e ...` as in `docs/RUNBOOK.md` (no `.env.*` file is written, C3); a question and a follow-up in one `session_id`, to see the answer prompt and the `memory` service handle the turn (the trace does not show the rewrite, ADR-139).
- risk: an f-string takes a `Prompt` and type-checks; the rendered pins catch it, not mypy.

### R4 — Record versions in `RunSettings` (M)
- files (change): `app/schemas/eval/score_history.py`, `tests/utils/eval/run_settings.py`; tests in `tests/unit/test_run_settings.py` and `tests/unit/test_eval_run_settings.py`. No change to `score_regression.py` (`_changes` compares keys generically).
- rule: each part is recorded under its own name when its version is not 1 and the run used the prompt it belongs to: answer parts (`chat-answer-rules`, `-context`, `-chunk`) always; `RunSettings.prompts` accepts only versions >= 2 (a 1 is refused, like any value that does not apply); grader and reformulator with `corrective`; question entities with `graph`; HyDE, multi-query, self-query with their own setting; rewrite, summary and memory parts never (a full run does not use them).
- test: an entry at version 1 is refused; run 0's settings serialise to `baseline.json`'s bytes (AC3); a version-2 part is written and read back; against the run before it, it is refused as not comparable without `EVAL_NEW_BASELINE`; with it, it starts a new series and is not compared (AC4); `test_committed_scores.py` and `test_baseline_frozen.py` pass untouched.
- executed how: build `RunSettings` for run 0's settings, compare with `baseline.json`; `pytest tests/unit/test_committed_scores.py`.

### R5 — Docs (S)
- files: `docs/decisions/ADR-154-prompt-package.md` (new; amends ADR-133: the prompt is frozen by a test and shows in the settings; Langfuse rejected; `app/prompt/` as an exception to the feature folders), pointer in ADR-133, `docs/DOMAIN_GLOSSARY.md`, `docs/EVALUATION.md` (replace "Frozen by review only: the prompt"), `docs/ARCHITECTURE.md` (repo layout), `.claude/rules/api-project-structure.md` (rule 6 lists `prompt/`), docstring of `ScoreRegression._segments`.
- executed how: grep for the ADR number and the replaced sentences.

## Docs to update in this PR
- [ ] spec.md (criteria checked off), ARCHITECTURE.md, DOMAIN_GLOSSARY.md (Prompt, Prompt version), EVALUATION.md, ADR-154, `api-project-structure.md`

## Not verified (said in advance, B2)
- The full eval (`pytest tests/eval`, about 1 hour) is not run: the rendered prompts are byte-identical, so the scores are assumed unchanged. R4 is exercised by building `RunSettings`, not by an eval run.

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| A prompt is reworded or mis-assembled while moving | a score moves silently (P2) | R2 on main's strings first; rendered pins untouched in R3 |
| A literal is left in a class | wording outside the pins | the `ast` test of AC7, shown failing before the move |
| Circular import: classes import `app/prompt`, which imports nothing from `app` | boot failure | layout test in R1; `NOT_FOUND_TEXT` moved to avoid the reverse import |
| Which prompts a run used is wrong in `RunSettings` | a missing or extra entry | the rule in R4, tested per setting |

## Assumptions
- No new runtime dependency (C2). No wording changes. Complexity: R1 S, R2 M, R3 L, R4 M, R5 S.
- Open questions 1 and 4 of spec.md are the maintainer's to confirm with the signature.
- Branch `feat/RAG-7.5-prompt-value`, made at implement time.
