# RAG-3.1 — Get the NestJS docs Markdown source

## Problem
The scope breakdown lists 3.1 "Get the NestJS docs Markdown source", done when "Files are in a local folder, file
count recorded". Ingestion (3.2 to 3.5) has nothing to read: the `documents` table expects `source_path` relative to
"the corpus folder" (ADR-112), but no such folder exists and nothing says which version of the docs it holds.

## Goal / business value
Ranked goal 2 (measured search quality) and non-negotiable P2: the golden dataset (5.1) and every eval run are only
comparable if the corpus is one fixed snapshot. So the source is pinned to a commit, not "latest". Goal 1: the fetch
is a short script that shows where the files come from.

## Scope
- in: a root helper script `fetch-corpus.sh` that downloads the Markdown of `nestjs/docs.nestjs.com` (MIT) at one
  pinned commit into `api/assets/corpus/` (the `content/` tree, `.md` files only, folder structure kept), checks the file count
  against the recorded one and prints both; `api/assets/corpus/` in `.gitignore`; ADR-114 recording source, commit, folder and
  count; README and ARCHITECTURE pointers.
- **out (explicit):** reading, chunking, embedding or storing the files (3.2 to 3.5); mounting `api/assets/corpus/` into the
  api or worker container (the consumer ticket, 3.3, decides how it reaches the file); non-Markdown files (the one
  `.json` and all images); committing the corpus to git; refreshing to a newer commit (a deliberate later change,
  which re-records the count and, by P2, re-baselines the eval); any change to `api/`, CI or `api/openapi.json`.

## Acceptance criteria
- [x] AC1 Given a clean checkout, when `./fetch-corpus.sh` runs, then `api/assets/corpus/` holds the pinned commit's `.md`
      files under their original sub-folders and the script prints the commit and the file count.
- [x] AC2 The printed count equals the count recorded in ADR-114 (193 at the time of writing; the script exits non-zero
      with a message if they differ, so a silent change of source cannot pass).
- [x] AC3 Given `api/assets/corpus/` already exists, when the script runs again, then the result is identical (same files, same
      count), and no stale file remains. `api/assets/corpus/` is wholly owned by the script: nothing is kept by hand there.
- [x] AC4 `git status` shows `api/assets/corpus/` as ignored, so no document reaches the public repo by accident (A6).
- [x] AC5 ADR-114, README and ARCHITECTURE name the source, the pinned commit, the folder and the count.
- [x] AC6 The script does no network call other than `git` to github.com, sends nothing out (P1), and stores nothing
      outside `api/assets/corpus/` and a temporary directory it removes.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| No network or github.com unreachable | exit non-zero with a message; `api/assets/corpus/` is left as it was | plan, R1 |
| Fetch stops half way | `api/assets/corpus/` is replaced only after the full download and the count check pass, by a rename inside the repo folder | plan, R1 |
| Count differs from the recorded one | exit non-zero, show both numbers, leave `api/assets/corpus/` untouched | AC2 |
| `git` not installed | exit non-zero naming `git` | plan, R1 |
| A path with spaces or non-ASCII | kept as is: the checked-out tree is filtered in place with `find -exec`, nothing is re-split | plan, R1 |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Commit the corpus or fetch it? | Fetch, pinned, and gitignored: ~190 files of third-party text stay out of the public repo, the pin keeps it reproducible | Yes, at approval |
| 2 | Folder name and level | `api/assets/corpus/` (the maintainer's choice after approval, replacing `corpus/` at the repo root; `assets` is also in `api/.dockerignore`), holding the contents of `content/` directly, so `source_path` is e.g. `first-steps.md` and `fundamentals/custom-providers.md` | Yes, at approval |
| 3 | Which commit | The `master` HEAD at implementation time (`520d3b0` today); the implementer re-reads it and writes the real SHA and count into ADR-114 | No |
| 4 | Are `.md` files outside `content/` part of the corpus | No: the root README, CONTRIBUTING and similar are not documentation pages | No |
| 5 | Is the licence acceptable | MIT, so yes; the script keeps the upstream `LICENSE` beside the files and ADR-114 names the licence | No |
