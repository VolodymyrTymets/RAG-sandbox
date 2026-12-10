# RAG-4.3 — Sources under each answer

## Problem
The chat stream (RAG-4.2) answers from the retrieved chunks but does not say which ones. The user cannot check an
answer against the docs. The scope breakdown says: "Each answer lists the files and headings it used".

## Goal / business value
Ranked goals 1 and 2: seeing what retrieval gave the model is how a bad answer is told apart from a bad search.

## Scope
- in: a `sources` event in `POST /api/v1/chat/stream`; its schema; the rule for which sources are listed; ADR-122; docs.
- **out (explicit):** the chat page and the source chips (4.6, no change to `client/`); storing sources (4.4);
  a relevance threshold or a better "not found" decision (4.5); having the model cite sources (changes the frozen
  prompt, P2); links or anchors to docs.nestjs.com; chunk ids, text or distances in the stream; `POST /search`.

## Acceptance criteria
- [ ] AC1 Given a question answered from chunks, then after the last `token` and before `done` the stream has exactly
      one `sources` event: `{"sources": [{"source_path", "headings"}]}`.
- [ ] AC2 The list holds the file and heading path of every chunk that was put in the prompt, nearest first.
- [ ] AC3 Two chunks with the same file and heading path appear once, at the place of the nearer one.
- [ ] AC4 When the answer is "not found in the docs" (no chunk, an empty model answer, or the model replying with
      that text), `sources` is an empty list.
- [ ] AC5 A stream that ends with `error` has no `sources` event.
- [ ] AC6 Nothing else changes: the other events, the status codes, the prompt, `RETRIEVAL_TOP_K` and the model
      options stay as ADR-117 set them (P2). No source path or answer appears in a log line (D8).

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| Chunk with no heading (text before the first one) | listed with `"headings": []` | assumption |
| Same heading path in two files | two entries | design |
| Model writes `Not found in the docs.` (case, full stop, quotes, markdown emphasis) | treated as not found | assumption |
| Model says "not found in the docs" and then goes on answering | sources listed; making the refusal reliable is 4.5 | assumption |
| The model answers something unrelated to the chunks | the chunks are still listed: they are what it was given | assumption (Q1) |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Is "used" every chunk given to the model, or only those it cites? | Every chunk given: citing needs a prompt change, a frozen baseline setting (P2) | yes, at approval |
| 2 | Are sources sent before or after the answer? | After: only then is it known that the answer is not "not found" (the glossary: such an answer has no sources) | yes, at approval |
| 3 | Is the event sent when the list is empty? | Yes, so a successful stream always has the same shape | no |
