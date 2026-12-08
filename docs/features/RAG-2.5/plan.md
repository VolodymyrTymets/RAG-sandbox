# RAG-2.5 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr - 2026-12-08

Pattern followed: `docs/features/RAG-2.4/` (spec + plan, evidence in the PR body). No code is written, so there is no
code precedent to follow and no new pattern, so no ADR.
Branch: `chore/RAG-2.5-close-seeds`.

## Contract changes
- boundary: none. No route or schema, so `api/openapi.json` is not regenerated.
- data: none. No revision and no seed item is added or edited.
- generated output: none.

## Requirements (ordered, each independently verifiable)

### R1 — Prove the done-criterion on the current head (S)
- files: none changed. Read-only: `api/app/seeds/`, `api/tests/integration/db/test_db_seed_*.py`,
  `api/tests/e2e/test_db_seed_entrypoints.py`.
- layer: none (verification only).
- test: the existing tests named in spec AC1 to AC4, unchanged.
- executed how: `uv --directory api run pytest -m db tests/integration/db/test_db_seed_registry_run.py
  tests/integration/db/test_db_seed_init_admin.py tests/integration/db/test_db_seed_init_client.py` (needs Docker);
  then `uv --directory api run pytest -m e2e tests/e2e/test_db_seed_entrypoints.py`. Output goes into the PR body.
- risk: Docker is not running, or a test is red on `main`. If red, stop and report (B4); if no Docker, list under
  "Not verified" and do not claim done (B1).

### R2 — Record it (S)
- files: `docs/features/RAG-2.5/spec.md` (tick AC1 to AC5 with the observed results), `docs/features/RAG-2.5/plan.md`
  (this file; the signature is the maintainer's).
- layer: docs.
- commit: stage only the two named files (`git add docs/features/RAG-2.5/spec.md docs/features/RAG-2.5/plan.md`), never
  `-A` or `.`: the untracked `dump.rdb` and `.serena/` must not reach the public repo (A6).
- test: none; check is that each ticked AC names a test that ran.
- executed how: not applicable; read against the R1 output.
- risk: none.

## Verification and evidence
- Commands, each with its real output in the PR body: `uv --directory api run ruff check .`,
  `uv --directory api run ruff format --check .`, `uv --directory api run mypy`,
  `uv --directory api run pytest -m "not db and not redis"`, `uv --directory api run pytest -m db` and
  `uv --directory api run pytest -m e2e`.
- Not verified, stated in the PR: the maintainer's persistent dev volume; the scope doc status (the maintainer sets
  2.5 to Done there).

## Docs to update in this PR
- [x] docs/features/RAG-2.5/spec.md (acceptance criteria)
- [ ] docs/ARCHITECTURE.md, docs/DOMAIN_GLOSSARY.md, ADR: not needed, nothing structural or new.

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| "Both users exist" means something the tests do not check (a sign-in with each, say, which is 2.6) | 2.5 closes with a gap | the maintainer reads spec AC1 to AC4 at approval; a gap becomes its own ticket |
| Docker or the testcontainers image is unavailable, so db/e2e cannot run | no evidence, so not done (B1) | `docker info` before R1 |
| The sample password and emails are public in a public repo | none beyond development; seeds are development-only (AC4) | AC4 test shows production gets no account |

## Assumptions
- 2.5 is closed as already done, as 2.4 was (the maintainer confirms or changes this at approval).
- Complexity: R1 S, R2 S. One PR, one requirement, opened as a draft.
