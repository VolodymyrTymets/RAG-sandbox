# Refactoring: service naming and class size

Ticket: RAG-6.13-refactoring (decided). Branch `chore/RAG-6.13-refactoring`, its own PR separate from #58 and #59 (C1).
Base: branch off `feat/RAG-6.13-memory-ui`, because the 6.13 files it renames exist only there. Retarget to `main` after #58 and #59 merge.
Needs your sign-off before any code (F4): I will not start until you say so.

Approved-by: Volodymyr · 2026-12-29

## 1. Rename ChatHistoryTurnsService to ChatHistoryTurnsService
- File `api/app/services/chat/chat_history/chat_history_turns_service.py` becomes `chat_history_turns_service.py`.
- Update about 12 files that mention it: `dependencies.py`, `routers/chat.py`, `cli/consume_turns.py`, `chat_history_service.py`, `chat_memory.py`, `tests/utils/chat.py`, the unit and integration tests.
- Update docs: ARCHITECTURE, DOMAIN_GLOSSARY, `api-conventions.md`, `api-project-structure.md`, ADR-150.
- Do not rewrite ADR text beyond the name. Add a short "renamed in RAG-6.13-refactoring" note instead.
- Do the rename with Serena's `jet_brains_rename` or one `sed` pass, then grep for leftovers.

## 2. New rule `.claude/rules/naming.md`
- Rule: a variable, parameter or attribute that holds an instance is named after its class, in snake_case.
- Example: `memory_extractor: MemoryExtracting`, not `extractor`.
- Question for you: for a Protocol like `MemoryExtracting`, the name is `memory_extractor` (drop the `-ing`), as in your example. I will write that down as the rule.
- Scope: `api/app/**` and `api/tests/**`, loaded by path like the other rules.
- Allowed exception: a short name inside a method of the same class where the type is obvious (`self`, loop variables, `session`).
- Link it from `CLAUDE.md` "Where things live" only if there is room (the file must stay under 200 lines).

## 3. Apply the naming rule to existing code
- Hits found so far: `extractor`, `writer`, `recall`, `turns`, `publisher`, `grader`, `reformulator`, `rewriter`, `expander`, `hyde`, `unloader`, `searcher`.
- Files: `turn_consumer.py`, `consume_turns.py`, `state.py`, `summarizer.py`, `chat.py`, `retrievals/service.py`, `planning.py`, `graph_builder.py`, `contextual_chunks.py`, `multi_turn_scorer.py`, `dependencies.py`, routers.
- Risk: many keyword arguments are public, so tests and callers change too. Large diff, mechanical.
- Two commits (decided): the rule plus the 6.13 files first, then the rest.

## 4. Length limit in `api-service-classes.md`
- Add rule 8: a service class over a set size must be split by single responsibility (SOLID).
- Limits (decided): 200 lines per class, 60 lines per method. I read "fine" for the class limit; say if you meant a different number.
- Current offenders by file length: `retrievals/service.py` 289, `memory_extractor.py` 266, `contextual_chunks.py` 262, `turn_consumer.py` 248, `query_rewriter.py` 235, `document_consumer.py` 233.
- The rule applies to new and changed classes. Existing long classes are listed in the PR body and split in later tickets, not in this PR.

## Verification
- `ruff check`, `ruff format --check`, `mypy`, `pytest -m "not e2e and not redis"` all pass.
- Grep shows no `ChatHistoryTurnsService` left, and that `api/openapi.json` is unchanged.
- No behaviour change, so no new tests; the existing ones prove the rename.

## Out of scope
- Splitting the long classes.
- Renaming anything in `client/`.
- New ADR: the rules files are the record. Add one only if you want it.
