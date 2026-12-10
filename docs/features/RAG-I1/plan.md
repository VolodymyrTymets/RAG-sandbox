# RAG-I1 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr - 2026-12-10

Pattern followed: `api/app/core/events/` (the one subpackage today: a folder per concern, modules inside, a documented
`__init__.py`). Unlike it, the new `__init__.py` files re-export nothing, to avoid import cycles; ADR-119 states this. Grouping by feature is new for `services/`, `models/` and `schemas/`, so ADR-119 records it (rule D1).
Branch: `chore/RAG-I1-feature-folders`. Commits: `chore: RAG-I1 ...`.

## Contract changes
- boundary: none (no route, event, CLI flag or env variable changes). Internal import paths change; nothing outside `api/` imports them.
- data: none. No table, column or constraint changes, so no migration.
- generated output: `api/openapi.json` is re-exported with `uv --directory api run python -m app.cli --export-openapi` and must show no diff.

## Rules for every requirement
- Move with `git mv`. In a moved file only import lines and path mentions in docstrings change.
- New `__init__.py` files hold a docstring only, no re-exports (avoids import cycles). `app/models/__init__.py` keeps
  re-exporting every model from its new path. Importers of services and schemas use the full module path, as today.
- Test edits are limited to old paths: imports, `monkeypatch`/`patch` target strings, `caplog` logger names, path mentions
  in comments, and the sample input strings of `test_routers_use_service_providers.py` (same names, new module path). No
  expected value, assertion, marker or skip changes (rule B3).
- Gate after each: `ruff check`, `ruff format --check`, `mypy`, and the full `pytest` (needs Docker).

## Requirements (ordered, each independently verifiable)

### R0 — Baseline (S)
- files: none in the repo.
- executed how: on the untouched tree, the full gate set plus the OpenAPI export; the pass counts are recorded for R1 to R4.

### R1 — Models (M)
- files: `app/models/{auth,files,embedding,chat}/__init__.py` (new); `git mv` per the table in spec.md; delete the empty
  placeholder `app/models/auth.py`; change `app/models/__init__.py`, the `TYPE_CHECKING` imports inside models, and the
  importers under `app/` and `tests/`; the path mentions in the docstrings of `migrations/versions/0002_*.py` and `0003_*.py`
  (comment text only, no revision code).
- layer: models
- test: the existing `tests/unit/test_*_models.py`, `test_revision_*.py` and `tests/integration/db/test_db_migrations.py`
  (metadata equals the migrated schema).
- executed how: full `pytest`; `import app.models` lists the same table names as before; `import app.main` and
  `python -m app.cli --help` succeed (import cycles).
- risk: a model dropped from `Base.metadata`; the table-name comparison above catches it.

### R2 — Services (M)
- files: `app/services/{auth,files,embedding,chat}/__init__.py` (new); `git mv` per the table; delete the placeholder
  `app/services/auth.py`; change `app/dependencies.py`, `app/routers/`, `app/cli/`, `app/seeds/`, `tests/` imports,
  patch strings (`app.services.password_auth.*`) and logger names.
- layer: services
- test: existing service, router and CLI tests; `tests/unit/test_routers_use_service_providers.py` still matches the
  `app.services` prefix and must still pass, with only the paths in its sample strings updated.
- executed how: full `pytest`; `import app.main` and `python -m app.cli --help` succeed.
- risk: a patch string left on an old path fails loudly (`ModuleNotFoundError`), not silently.

### R3 — Schemas, and the layout test (S)
- files: `app/schemas/{auth,files,embedding,chat}/__init__.py` (new); `git mv` per the table; change importers;
  `tests/unit/test_feature_layout.py` (new).
- layer: schemas
- test: `test_feature_layout.py` asserts that the top-level modules of `app.services`, `app.models` and `app.schemas` are
  exactly `health`, `system`, `health` (it follows `tests/unit/test_routers_layout.py`, which walks a package with
  `pkgutil`), that each of the three has the four feature packages, and that every module under
  them imports. It is run once before the move of schemas and must fail.
- executed how: full `pytest`; `import app.main` and `python -m app.cli --help`; OpenAPI export, then `git diff --exit-code api/openapi.json`.
- evidence: the layout test failing before and passing after; the empty OpenAPI diff.

### R4 — Rule and docs (S)
- files: `.claude/rules/api-project-structure.md` (new, `paths: api/app/**`: the folders, what belongs in each, when a module
  stays top-level, adding a feature folder needs the layout test updated); `.claude/rules/api-conventions.md` rule 1
  (point to it); `docs/decisions/ADR-119-api-feature-folders.md` (new; says why the ingestion folder is called
  `embedding`: the task names it, and storing embeddings in 3.4 lands there); `docs/ARCHITECTURE.md` (repo layout and the two
  boundary rows with moved paths); docstrings in `app/` that name old paths.
- layer: docs
- confirmation: `.claude/**` is "ask first" in `protected-paths.md`, so both rule files need the human's yes at write
  time; the new wording of rule 1 is reviewed with ADR-119.
- test: over `api/app/`, `api/tests/`, `api/migrations/`, `docs/ARCHITECTURE.md` and `.claude/rules/`, a grep finds
  nothing for (a) the file form `app/<package>/<old module>.py` of every moved row, and (b) the dotted form
  `app.<package>.<old module>` of every moved module whose name is not also a folder name. The five that are
  (`services.chat`, `services.files`, `schemas.chat`, `schemas.files`, `schemas.auth`) are prefixes of their new paths;
  mypy, the full test run and the layout test cover them.
- executed how: `docker compose up -d --build`; `GET /api/v1/health` is 200; sign in as the seeded client and
  `GET` the account; `POST /api/v1/chat/stream` answers; `ping` worker and `ingest` containers stay up and
  `--publish-corpus` produces chunk-count log lines from `ingest`.
- evidence: those requests and responses and the `ingest` log lines; pass counts for R1 to R3 against the R0 baseline.

## Docs to update in this PR
- [x] docs/features/RAG-I1/spec.md (acceptance criteria checked off)
- [x] docs/ARCHITECTURE.md — layout and moved paths
- [x] docs/decisions/ADR-119 — feature folders
- [x] docs/DOMAIN_GLOSSARY.md — no new terms

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| An import cycle appears once `app.models.<feature>` packages exist | the app does not start | R1 runs `import app.main` and the CLI modules first |
| A stale `__pycache__` or an old image hides a broken path | green here, broken in Docker | R4 rebuilds the image; e2e `test_docker_image.py` is in the full run |
| Open branches that edit moved files conflict | rework | `gh pr list` before R1 |

## Assumptions
- Task I1 is ticket `RAG-I1`; it is a `chore:`, with no behaviour change.
- "api/services/..." in the task means `api/app/services/...`.
- `routers/`, `core/`, `cli/`, `seeds/`, `workers/` and `tests/` keep their layout.
- Older ADRs and feature folders keep the old paths: they record what was true then.
