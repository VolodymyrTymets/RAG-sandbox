# ADR-114 — Fetch the NestJS docs at a pinned commit into an untracked `api/assetss/corpus/`

- **Date:** 2026-12-09
- **Status:** accepted
- **Deciders:** maintainer
- **Ticket:** RAG-3.1

## Context
Ingestion (3.2 to 3.5) needs the NestJS docs as local Markdown. ADR-112 stores `documents.source_path` relative to "the corpus folder", but no folder or version was settled. The golden dataset (5.1) and every eval run are only comparable if the corpus never changes silently (P2).

## Decision
- Source: `https://github.com/nestjs/docs.nestjs.com`, MIT licence, the `.md` files under `content/`.
- Pin: commit `520d3b03a51e1eb6b98784aa39dff95a5711a157` (the `master` HEAD on 2026-12-09), not a branch.
- Count: **193** Markdown files. Measured on its own with `git ls-tree -r --name-only <commit> content | grep -c '\.md$'` before the script existed, and checked by the script on every run: it exits non-zero and leaves `api/assetss/corpus/` as it was if the count differs.
- Folder: `api/assetss/corpus/`, under the API folder where the code that reads it lives (the folder name `assetss` is the maintainer's), holding the contents of `content/` directly, so `source_path` is `first-steps.md` or `fundamentals/custom-providers.md`. Only `.md` files, folder structure kept, plus the upstream `LICENSE`. Size is about 4.6 MB.
- Fetched, not committed: `/api/assetss/` is in `.gitignore`. `./fetch-corpus.sh` (a root helper script, like `set-ports.sh`) downloads with `git` only and replaces `api/assetss/corpus/` wholly; nothing in it is edited by hand. `CORPUS_REPO` overrides the URL, only so the failure paths can be tested.
- Not part of the corpus: the one non-Markdown file under `content/` (a JSON file), images, and the upstream root `README.md` and `CONTRIBUTING.md`.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| Commit the corpus | about 190 files of third-party text in a public repo, and a history that grows with each refresh |
| Track `master` | the text moves under the eval; runs stop being comparable (P2) |
| The GitHub tarball or the docs website | a second network path and parser; `git` at a pin does the same with one |

## Consequences
- Positive: the same 193 files on every machine; a changed source fails loudly.
- Accepted cost: ingestion needs one run of `./fetch-corpus.sh` first; the pin disappears if upstream rewrites history (then a new pin is chosen).
- Follow-ups: 3.3 decides how `api/assetss/corpus/` reaches the api or worker container (it is inside the `./api` build context, so about 4.6 MB goes to the Docker daemon on each build, but the Dockerfile copies named folders only, so it is not in the image; it is not mounted today). Memory (P4): 4.6 MB of disk, no runtime cost.

## Revisit when
A newer docs snapshot is wanted. That is a new ticket: a new pin, a new count here, and a new baseline (P2).
