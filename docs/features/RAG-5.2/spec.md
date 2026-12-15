# RAG-5.2 — Review the golden dataset by hand

## Problem
`api/eval/golden_dataset.json` holds 46 cases drafted by `qwen3:8b` (RAG-5.1) and is marked `reviewed: false`. Some drafts are visibly
weak: q003 ("How does the service handle updating a product's photo?") does not stand alone, q004 is vague, q043 may be answerable by the docs.
Scores of 5.3 (recall@5, MRR), 5.4 (Ragas) and the baseline 5.6 are only meaningful on a reviewed set (Phase 5 "done when").

## Goal / business value
Goal 2 (measured search quality) and P2 (the dataset never changes silently: each change is visible in the diff and has a reason).
ADR-127 states that only a human flips `reviewed`; this task keeps that.

## Scope
- in: a read-only command `python -m app.cli --review-golden-dataset` that checks every case against the corpus folder and prints a
  Markdown review sheet: id, kind, question, expected answer, heading path, the excerpt and the passage around it in its file.
- in: your hand edits of `api/eval/golden_dataset.json` (fix or remove wrong cases) and `meta.reviewed: true`, made by the human.
- in: `docs/features/RAG-5.2/review.md`: one line per changed or dropped case with the reason, and the final counts.
- **out (explicit):** any judgement of a case by the agent, any edit of the dataset by the agent, a new schema field (`reviewed_at`/`reviewed_by`
  were declined), the runner and scores (5.3, 5.4), Langfuse (5.5), the baseline (5.6), regenerating the draft, a new dependency,
  any change to retrieval, chunking, prompt or settings, any API or client change.

## Acceptance criteria
- [ ] AC1 Given the committed file and the corpus folder, when the command runs, then it prints one section per case (46 for the draft), exits 0, and writes nothing.
- [ ] AC2 For each answerable case the sheet shows the passage of the source file around the excerpt, so the reader can check that the excerpt supports the answer.
- [ ] AC3 A case whose `source_path` is missing from the corpus, or whose excerpt is not verbatim in that file or in any chunk of it (the 5.3 matching rule, ADR-127), is marked `PROBLEM` in the sheet and the command exits 1 after printing everything.
- [ ] AC4 When the corpus digest differs from `meta.corpus_digest`, one `WARNING` line is printed at the top and the exit code is 1 (the dataset was drafted on another corpus).
- [ ] AC5 A missing or invalid dataset file, or a missing corpus folder: one line on stderr, exit 1, nothing on stdout.
- [ ] AC6 No Ollama, no Postgres, no network is used (P1); the command needs only the two folders.
- [ ] AC7 After the human review: all 46-or-fewer cases are checked, the file loads with the schema, `meta.reviewed` is `true`, the sheet shows no PROBLEM and no WARNING, and `review.md` lists every change with a reason.
- [ ] AC8 Counts after review still allow 5.3 to run: at least 30 answerable and at least 3 not-answerable cases. The committed-file test of 5.1 (`test_golden_dataset_file.py`) has its exact counts and `reviewed is False` replaced as the plan lists, with human approval in the PR; the total count assertion becomes answerable plus not-answerable; every other assertion of it passes unchanged.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| Excerpt found twice in the file | passage shown around the first occurrence; not a problem | plan |
| Excerpt found nowhere (the human edited it, or the corpus moved) | `PROBLEM`, exit 1 | plan |
| Not-answerable case | sheet shows question and the expected `NOT_FOUND_TEXT`; no passage | plan |
| A case removed by the human leaves a gap in ids | allowed: ids stay unique, never renumbered (a renumber would hide the diff, P2) | plan |
| Review leaves fewer than 30 answerable cases | stop, report; adding cases is a separate PR (B4, P2) | plan |
| The reviewer disagrees about a not-answerable case (q043 is answerable) | change `answerable`, `kind`, source by hand; the schema checks consistency | plan |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Sheet to stdout or to a file? | stdout; the human redirects it (`> sheet.md`). Not committed: it holds docs text, it is regenerable | no |
| 2 | How much of the file around the excerpt? | the excerpt's section, from the nearest heading line above to the next heading, cut to 40 lines | no |
| 3 | Is the review sheet a log (D8: no passages in logs)? | no: it is the command's output on purpose; the failure messages on stderr hold no case text | no |
| 4 | May the agent propose which cases look weak? | no, declined: the human reviews | decided |
