# RAG-5.2 — review log of the golden dataset

Reviewer: Volodymyr (by hand, from the sheet printed by `python -m app.cli --review-golden-dataset`, 2026-12-15).

| | Before | After |
|---|---|---|
| Cases | 46 | 46 |
| Answerable | 40 | 40 |
| Not answerable | 6 | 6 |
| `meta.reviewed` | `false` | `true` |

## Changes
None. The reviewer checked every question against its expected answer and its source passage and kept all 46 cases as drafted:
no case was fixed, no case was dropped, no id changed, and no source, excerpt or kind was edited. The only change in
`api/eval/golden_dataset.json` is `meta.reviewed`.

The weak drafts named at planning time (q003 does not stand alone, q004 is vague, q043 may be answerable) were looked at and kept
by the reviewer's decision. No reason was given beyond "kept as they are"; if run 0 (5.6) shows them to be a problem, a
change to the file is a PR of its own that says why (ADR-127, "Frozen").

## Checks run by the agent (not a judgement of any case)
- `uv --directory api run python -m app.cli --review-golden-dataset`: exit 0, 46 sections, 0 `PROBLEM`, 0 `WARNING`
  (every excerpt is in its file and in a chunk of it; the corpus digest equals `meta.corpus_digest`).
