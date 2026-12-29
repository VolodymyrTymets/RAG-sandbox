---
description: A service module holds classes, not loose functions - behaviour belongs to a service class, shared helpers are static methods.
paths:
  - "api/app/services/**"
  - "api/app/graph/**"
---

# Service modules hold classes

Source: maintainer review of PR #24 (RAG-5.1). It adds to `api-conventions.md` and `api-project-structure.md`.

1. **No module-level functions in a service file.** Every function a service module needs is a method of its service class: `PassagePicker`, `DatasetDrafter`, `CorpusPublisherService`. A module with a bunch of functions and no class is the pattern to avoid.
2. **A helper that uses no instance state is a `@staticmethod`** of the class it serves, and other code calls it as `ClassName.helper(...)`. Do not leave it as a free function "because it is pure".
3. **A function that is only used from outside its own service goes to the class that owns the idea**, not into a shared `utils` module. If two services need it, put it as a static method on the one that owns the concept and import that class from the other.
4. **A file reader, writer or loader is a service class too** (for example `GoldenDatasetFile` with `load`, `write` and `render` as static methods), not a set of functions.
5. **What may stay at module level:** constants, exceptions, dataclasses and protocols that belong to the service, and the module logger. Nothing that runs logic.
6. **A private helper is a `_name` method** (static where it can be). The leading underscore keeps it out of the class's public surface; it does not make a module function acceptable.
7. **Tests call the class** (`PassagePicker.corpus_digest(...)`), so a rename or a move shows up as one import, not as a hunt for loose functions.

8. **A service class stays short.** At most 200 lines per class and 60 lines per method. A class that grows past that is split into smaller classes with one responsibility each (the single-responsibility principle of SOLID), each given to the first one as a collaborator. The limit applies to new classes (RAG-6.13-refactoring); a change must not push a class over it or grow one that is already over it. An existing class over the limit is split in its own ticket, not as a side effect of another change (C1). At the time of writing `RetrievalService` (about 240 lines, its `__init__` about 68) and `ContextualChunkBuilder` (about 200) are over.

Not covered: `app/core/`, `app/cli/`, `app/routers/` and `app/schemas/`. Those packages have their own shapes (`api-project-structure.md`, rule 6).
