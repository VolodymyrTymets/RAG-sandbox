# ADR-122 — The chat stream lists its sources in one event after the answer

- **Date:** 2026-12-10
- **Status:** accepted
- **Deciders:** maintainer
- **Ticket:** RAG-4.3

## Context
Task 4.3 says each answer lists the files and headings it used. ADR-117 left room for a `sources` event. Retrieval knows the chunks before
the model starts; whether the answer used any of them is only known when it ends, because the prompt lets the model reply "not found in the
docs". The glossary already says such an answer has no sources.

## Decision
- **One `sources` event**, `{"sources": [{"source_path", "headings"}]}`, after the last `token` and before `done`. A successful stream always
  has it, with an empty list when there is nothing to list. A stream that ends with `error` has none.
- **Every chunk put in the prompt is listed**, nearest first. The model is not asked which ones it used: that changes the prompt, a frozen
  baseline setting (P2).
- **One entry per file and heading path.** Two pieces of one long section are one source, at the place of the nearer one.
- **A "not found in the docs" answer lists nothing.** It is recognised when the whole answer is that text, ignoring case and any quotes,
  markdown emphasis or full stop around it (`app/services/chat/chat_sources.py`).
- **No ids, text or distances** in the event. `POST /search` shows those.
- **4.4 stores chunks, not these entries:** `chat_message_sources` has one row per chunk (ADR-113), and none when this list is empty.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| Sources before the first token | a "not found" answer would already show sources |
| The model cites the chunk numbers it used | changes the frozen prompt (P2) and depends on the model doing it right |
| One entry per chunk, with id and distance | repeats a section; the client shows files and headings |

## Consequences
- Up to `RETRIEVAL_TOP_K` entries are listed even when the answer needed one: the list says what the model was given, not what it relied on.
- A refusal worded differently ("The docs do not say") still lists sources. Making the no-answer decision reliable is 4.5.
- Memory (P4): the route keeps the answer's text until the stream ends; negligible.

## Revisit when
4.5 decides "no answer" before the model is asked, or evaluation (5.x) shows the list should hold only the chunks the answer relied on.
