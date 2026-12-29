---
description: An attribute, parameter or variable that holds an instance is named after its class, in snake_case.
paths:
  - "api/app/**"
  - "api/tests/**"
---

# Instances are named after their class

Source: maintainer decision, RAG-6.13-refactoring. It adds to `python-core.md`.

1. **The name says the class.** A parameter, attribute or variable that holds a service, extractor, writer or other collaborator is the class name in snake_case: `memory_extractor: MemoryExtracting`, `memory_writer: MemoryWriter`, `chat_history_turns_service: ChatHistoryTurnsService`. Not `extractor`, `writer`, `turns`.
2. **An `-ing` Protocol is held under its agent noun**, or its plain noun where the class has one: `MemoryExtracting` as `memory_extractor`, `MemoryRecalling` as `memory_recall`, `QueryRewriting` as `query_rewriter`. An `-er` Protocol keeps its name (`TurnReader` as `turn_reader`). The words of the class stay; only the ending changes.
3. **Private attributes keep the underscore** (`self._memory_extractor`).
4. **Keyword arguments follow the same name**, so a caller writes `memory_extractor=...`, and a test double goes into the same keyword.
5. **Allowed short names:** `self`, loop and comprehension variables, a `session` inside a method that opens one, and a name that is the whole point of a narrow helper. A short name is never allowed for a constructor parameter or a dataclass field.
6. **Tests follow it too**: a fake is `fake_memory_extractor`, not `fake` or `extractor`.
7. **Renames go with their file's commit**: do not leave a half-renamed class.
8. **Scope.** The rule applies to new code and to the 6.13, retrieval, chat and graph services renamed in RAG-6.13-refactoring. Older names (for example `TurnContext.chat`, `observer` and `memory`, `GraphRag.extractor` and `reader`, the dependency parameters of `routers/chat.py`, and the test fakes) change in their own ticket, not as a side effect of another change (C1).
