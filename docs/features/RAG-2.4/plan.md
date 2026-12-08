# RAG-2.4 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr - 2026-12-08

Pattern followed: `docs/features/RAG-2.3/` (spec + plan, evidence in the PR body). No code is written, so there is no
code precedent to follow and no new pattern, so no ADR.
Branch: `chore/RAG-2.4-close-migrations`.

## Contract changes
- boundary: none. No route or schema, so `api/openapi.json` is not regenerated.
- data: none. No revision is added or edited; head stays `0003_chat`.
- generated output: none.

## Requirements (ordered, each independently verifiable)

### R1 — Prove the done-criterion on the current head (S)
- files: none changed. Read-only: `api/tests/integration/db/test_db_migrations.py`, `api/migrations/`,
  `api/docker-entrypoint.sh`.
- layer: none (verification only).
- test: the existing tests named in spec AC1 to AC3, unchanged.
- executed how: `uv --directory api run pytest -m db tests/integration/db/test_db_migrations.py` (fresh container,
  needs Docker); then `uv --directory api run pytest -m e2e` for AC4 (the image migrates a fresh database on boot).
  Output goes into the PR body.
- risk: Docker is not running, or a test is red on `main`. If red, stop and report (B4); if no Docker, list under
  "Not verified" and do not claim done (B1).

### R2 — Record it (S)
- files: `docs/features/RAG-2.4/spec.md` (tick AC1 to AC5 with the observed results), `docs/features/RAG-2.4/plan.md`
  (this file; the signature is the maintainer's).
- layer: docs.
- commit: stage only the two named files (`git add docs/features/RAG-2.4/spec.md docs/features/RAG-2.4/plan.md`), never
  `-A` or `.`: the untracked `dump.rdb` and `.serena/` must not reach the public repo (A6). Ignoring them is a separate `chore`.
- test: none; check is that each ticked AC names a test that ran.
- executed how: not applicable; read against the R1 output.
- risk: none.

## Verification and evidence
- Commands, each with its real output in the PR body: `uv --directory api run ruff check .`,
  `uv --directory api run ruff format --check .`, `uv --directory api run mypy`,
  `uv --directory api run pytest -m "not db and not redis"`, then `pytest -m db` and `pytest -m e2e`.
- Not verified, stated in the PR: the maintainer's persistent dev volume; the scope doc status (the maintainer sets
  2.4 to Done there).

## Docs to update in this PR
- [x] docs/features/RAG-2.4/spec.md (acceptance criteria)
- [ ] docs/ARCHITECTURE.md, docs/DOMAIN_GLOSSARY.md, ADR: not needed, nothing structural or new.

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| The existing tests do not cover something the maintainer means by "up and down cleanly" | 2.4 closes with a gap | the maintainer reads spec AC1 to AC4 at approval; a gap becomes its own ticket |
| Docker or the testcontainers image is unavailable here, so db/e2e cannot run | no evidence, so not done (B1) | `docker info` before R1 |
| Stale `2.4` comments in `env.py` and the models mislead a reader | cosmetic | out of scope; file as a separate `chore` in the PR body (E2) |

## Assumptions
- 2.4 is closed as already done (the maintainer chose this; no gap-fillers).
- Complexity: R1 S, R2 S. One PR, one requirement, opened as a draft.
