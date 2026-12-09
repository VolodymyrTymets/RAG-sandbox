#!/bin/sh
# Fetches the NestJS docs Markdown (the corpus, ADR-114) into api/assetss/corpus at one pinned commit, so every eval run reads
# the same text (P2). Only git talks to github.com; nothing is sent anywhere (P1).
# api/assetss/corpus/ holds the contents of the upstream content/ folder (so source_path is e.g. fundamentals/custom-providers.md),
# only the .md files, plus the upstream LICENSE. The script owns that folder: each run REPLACES it, nothing is kept by hand.
# The old copy is replaced only after the download and the count check pass.
# Usage: ./fetch-corpus.sh
set -eu

# Work relative to this script (the repo root), not the caller's directory.
cd "$(dirname "$0")"

REPO="${CORPUS_REPO:-https://github.com/nestjs/docs.nestjs.com}"
COMMIT=520d3b03a51e1eb6b98784aa39dff95a5711a157
# Where the corpus lives, relative to the repo root (ADR-114). api/assetss/ is git-ignored.
CORPUS_DIR=api/assetss/corpus
# Measured on its own with `git ls-tree -r --name-only <COMMIT> content | grep -c '\.md$'`, not copied from this script.
EXPECTED_COUNT=193

if ! command -v git >/dev/null 2>&1; then
  echo "git is required to fetch the corpus." >&2
  exit 1
fi

# Staging lives in the repo folder, so the final swap is a rename on one filesystem. It is ignored by git and removed
# on exit, including the old copy of the corpus that moves into it.
STAGE=".corpus.tmp.$$"
# A signal must stop the script, not only clean up: otherwise it would carry on after the staging dir is gone.
trap 'rm -rf "$STAGE"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
mkdir "$STAGE" "$STAGE/repo"

echo "Fetching $REPO at $COMMIT ..."
git -C "$STAGE/repo" init -q
git -C "$STAGE/repo" remote add origin "$REPO"
git -C "$STAGE/repo" sparse-checkout set content
git -C "$STAGE/repo" fetch -q --depth 1 --filter=blob:none origin "$COMMIT"
git -C "$STAGE/repo" checkout -q FETCH_HEAD

# Copy the contents of content/ (no content/ level, no .git), then keep only Markdown. The root README and
# CONTRIBUTING of the upstream repo never enter, because only content/ is copied.
mkdir "$STAGE/corpus"
cp -R "$STAGE/repo/content/." "$STAGE/corpus/"
find "$STAGE/corpus" -type f ! -name '*.md' -exec rm {} +
find "$STAGE/corpus" -depth -type d -empty -exec rmdir {} \;
COUNT=$(find "$STAGE/corpus" -type f -name '*.md' | wc -l | tr -d ' ')
if [ "$COUNT" != "$EXPECTED_COUNT" ]; then
  echo "Expected $EXPECTED_COUNT Markdown files at $COMMIT but found $COUNT; $CORPUS_DIR was left untouched." >&2
  exit 1
fi
# After the count, so the licence is not part of it.
cp "$STAGE/repo/LICENSE" "$STAGE/corpus/LICENSE"

if [ -d "$CORPUS_DIR" ]; then
  mv "$CORPUS_DIR" "$STAGE/old"
fi
mkdir -p "$(dirname "$CORPUS_DIR")"
mv "$STAGE/corpus" "$CORPUS_DIR"

echo "commit: $COMMIT"
echo "files:  $COUNT Markdown files in ./$CORPUS_DIR"
