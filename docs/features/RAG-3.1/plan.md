# RAG-3.1 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr - 2026-12-09

Pattern followed: `set-ports.sh` and `move-env.sh` at the repo root (POSIX `sh`, `set -eu`, `cd "$(dirname "$0")"`,
usage text; the root helper scripts of ADR-106, ADR-108 and ADR-109). No script in `api/` or `client/` fits: this is
repo setup, not application code. No new pattern, so the ADR (114) records a decision, not a pattern.
Branch: `feat/RAG-3.1-nestjs-docs-source`.

## Contract changes
- boundary: none. No route or schema changes, so `api/openapi.json` is not regenerated.
- data: a new untracked folder `api/assets/corpus/` (about 190 Markdown files, a few MB). No database change.
  Rollback: delete `api/assets/corpus/` and the script.
- generated output: none. `api/assets/corpus/` is fetched, ignored by git and never hand-edited.

## Requirements (ordered, each independently verifiable)

### R1 — The fetch script (M)
- files: `fetch-corpus.sh` (new, executable), `.gitignore` (change: add the anchored `/api/assets/` and `/.corpus.tmp.*`, so only that folder is ignored).
- layer: repo root helper script.
- behaviour: constants `REPO`, `COMMIT` (full 40-character SHA) and `EXPECTED_COUNT` at the top. First
  `command -v git`, else exit non-zero with "git is required". Layout of the staging dir `.corpus.tmp.$$` at the
  repo root (same filesystem as `api/assets/corpus/`, so the swap is a rename; removed by `trap`):
  - `.corpus.tmp.$$/repo`: the git work tree. `git init`, `git fetch --depth 1 origin <COMMIT>`, sparse checkout.
  - `.corpus.tmp.$$/corpus`: built by copying `repo/content/` (its contents, so no `content/` level and no `.git`).
    The filter `find .corpus.tmp.$$/corpus -type f ! -name '*.md' -exec rm {} +` runs only here (POSIX, safe for
    spaces and non-ASCII names, no `-print0`), so the root README and CONTRIBUTING of the upstream repo never enter.
  - Then copy `repo/LICENSE` into `.corpus.tmp.$$/corpus` (after the filter). `LICENSE` is not `.md`, so it is not in
    `EXPECTED_COUNT`; the count runs only on `.corpus.tmp.$$/corpus` with `find ... -name '*.md' | wc -l`.
  Only if the count equals `EXPECTED_COUNT`, swap by renames: move the old `api/assets/corpus/` aside, rename
  `.corpus.tmp.$$/corpus` to `api/assets/corpus/` (never the staging root), then remove the old copy. The script therefore
  **deletes the previous `api/assets/corpus/`**. The signature carries no C4 exception, so the implementer asks for explicit
  confirmation in the same message before the first run that replaces an existing `api/assets/corpus/` (R1 step 2, and every
  later re-run); the first run, when `api/assets/corpus/` does not exist, deletes nothing.
  Any failure exits non-zero before `api/assets/corpus/` is touched.
- test: the repo has no shell-test precedent and `api/tests` is for the API, so no new test framework (C2). The check
  is the runs below; an automated test is a follow-up if wanted.
- executed how (outputs go in the PR body, B5). Failing runs use a copy of the script in the scratchpad, with a
  copy of the real `api/assets/corpus/` placed beside it first (`cp -R api/assets/corpus <scratch>/api/assets/corpus`), because the script works
  relative to its own folder:
  1. Real run: `./fetch-corpus.sh`; show commit, count and `find api/assets/corpus -name '*.md' | wc -l`.
  2. Idempotence and stale files: record `find api/assets/corpus -type f -exec shasum {} + | sort` (list A); add
     `api/assets/corpus/stale.md`; run again; show `stale.md` is gone and the new sorted list equals A.
  3. Wrong count: scratch copy with a wrong `EXPECTED_COUNT`; show a non-zero exit, both numbers, and the
     checksum list of the scratch `api/assets/corpus/` identical before and after.
  4. No network: scratch copy with `REPO` pointing at an unreachable URL; same before and after check.
  5. No `git`: a scratch `bin/` with symlinks to every tool the script uses except `git`, run with
     `PATH=<scratch>/bin:/bin`; show the "git is required" message, not only a non-zero exit (removing `/usr/bin`
     would break `dirname` first and prove nothing).
  6. `git status --short` and `git check-ignore -v api/assets/corpus` show `api/assets/corpus/` ignored; `ls -a api/assets/corpus` shows no `.git`
     and no `content/` level, and `api/assets/corpus/first-steps.md` exists; `find api/assets/corpus -name '* *'` shows whether any path
     has a space, and the copied names match the upstream `content/` tree listing.
- risk: `git fetch <sha>` of an arbitrary commit can be refused by a server. GitHub allows it for reachable commits;
  the fallback is a `git clone` of `master` plus a deeper fetch and `git checkout <COMMIT>`, still git to
  github.com only (AC6).

### R2 — Record the decision and the count (S)
- files: `docs/decisions/ADR-114-nestjs-docs-corpus-source.md` (new, from `ADR-000-template.md`),
  `fetch-corpus.sh` (change: the real count, written after R1 shows it).
- layer: docs.
- test: none; the check is that the count in the ADR, in the script and in the script's output are the same number.
- executed how: R1 output against the ADR text. The ADR holds: source and licence, the pinned SHA, the folder and the
  `source_path` rule, the count and how it was measured, why fetched and not committed (open question 1), and that
  a refresh is a new ticket and a new baseline (P2).
- risk: none.

### R3 — Pointers in the existing docs (S)
- files: `README.md` (Quick start: one line, `./fetch-corpus.sh`; source, short SHA and count in one sentence),
  `docs/ARCHITECTURE.md` (repo layout row for `api/assets/corpus/` and `fetch-corpus.sh`, with source, short SHA and count;
  "Where data truth lives": the corpus folder is the source of `documents`),
  `docs/DOMAIN_GLOSSARY.md` (a "Corpus" row), `docs/features/RAG-3.1/spec.md` (tick the ACs with observed results).
- layer: docs.
- test: none; read against R1 output.
- executed how: not applicable.
- risk: ARCHITECTURE says "Nothing writes to the corpus tables yet"; keep that true (this ticket writes none).

## Verification and evidence
- Python and TypeScript are not touched, so lint, mypy, pytest and the client gates have nothing to check; they still
  run once each on the branch and their real output goes in the PR body (B1, B2): `uv --directory api run ruff check .`,
  `uv --directory api run pytest -m "not db and not redis"`, `pnpm --dir client lint`.
- The change itself is executed: R1 runs, counts and the idempotence diff go in the PR body (B5).
- Not verified, stated in the PR: that the downstream consumer (3.3) can read `api/assets/corpus/` from a container; the
  scope doc status (the maintainer sets 3.1 to Done there).
- Staging: `git add` only the named files, never `-A` or `.` (untracked `dump.rdb` and `.serena/` stay out, A6).

## Docs to update in this PR
- [ ] docs/features/RAG-3.1/spec.md (acceptance criteria checked off)
- [ ] docs/ARCHITECTURE.md — repo layout row and data-truth sentence
- [ ] docs/DOMAIN_GLOSSARY.md — Corpus
- [ ] docs/decisions/ADR-114 — corpus source, pin and location

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| GitHub refuses a fetch by SHA, or the sparse checkout is slow | R1 needs the fallback; the repo is ~70 MB | try the fetch by hand in the scratchpad before writing the script |
| The upstream repo is later force-pushed so the SHA disappears | the pin stops working, count check fails loudly | the check is deliberate; ADR-114 names the fallback (a new pin and a new baseline) |
| The 193 count includes pages that are not docs (e.g. a stub or a changelog) | noise in retrieval later | list the paths in R1 and name any odd ones in ADR-114; excluding them is a decision for the maintainer, not silent |

## Assumptions
- Gate history: three BLOCK rounds, all fixed in this file (layout of `api/assets/corpus/`, failing-run evidence, edge cases,
  the C4 delete, an unanchored ignore). After the third, per F2, the maintainer chose "ask before the re-run" for the
  delete. The gate is not run a fourth time.
- Fetched, pinned and gitignored, not committed (spec open question 1); `api/assets/corpus/`, also listed in `api/.dockerignore` (question 2; the maintainer moved it there from `corpus/` after approval).
- Pinned to the `master` HEAD on the day of implementation; today `520d3b03a51e1eb6b98784aa39dff95a5711a157`, 193 `.md` files under `content/`.
- A shell script is acceptable as a repo helper, as `set-ports.sh` is; Python in `api/scripts/` is not, because it
  would make the API image carry a download tool.
- Complexity: R1 M, R2 S, R3 S. One PR, one requirement, opened as a draft.
