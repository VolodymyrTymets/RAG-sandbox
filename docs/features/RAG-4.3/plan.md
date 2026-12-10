# RAG-4.3 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr · 2026-12-10 

Pattern followed: `api/app/services/chat/chat_prompt.py` (a pure module beside `ChatService`, unit-tested without a
model) and the event schemas in `api/app/schemas/chat/chat.py` used by `api/app/routers/chat.py` (ADR-117, which
already names the `sources` event). Branch: `feat/RAG-4.3-chat-sources` from `main`.

## Contract changes
- boundary: `POST /api/v1/chat/stream` gains `event: sources`, data `{"sources": [{"source_path": str, "headings":
  [str]}]}`, once, after the last `token` and before `done`. Additive: ADR-117 tells clients to ignore unknown events,
  and there is no consumer yet (4.6). A successful stream is now `token`s, `sources`, `done`.
- data: none; no migration. config: none.
- generated output: `api/openapi.json` (the route description changes), with
  `uv --directory api run python -m app.cli --export-openapi`.

## Requirements (ordered, each independently verifiable)

### R1 — Which sources an answer lists (S)
- files: `api/app/services/chat/chat_sources.py` (new), `api/tests/unit/test_chat_sources.py` (new)
- layer: pure service module, no I/O.
- behaviour: `SourceEntry` (frozen dataclass: `source_path`, `headings: tuple[str, ...]`) and
  `list_sources(answer: str, chunks: Sequence[RetrievedChunk]) -> list[SourceEntry]`: `[]` when the answer is the not-found
  text, else one `SourceEntry` per distinct `(source_path, headings)` in the order of the chunks. "Is the not-found text":
  strip whitespace, quotes, backticks, `*`, `_` and a final `.` from both ends, casefold, equal to `NOT_FOUND_TEXT`.
- test: parametrized: order kept; duplicates collapsed to the first; same headings in two files give two; no headings;
  no chunks; the not-found variants of the spec give `[]`; a longer answer that contains the text keeps the sources.
- executed how: `uv --directory api run pytest tests/unit/test_chat_sources.py`.
- risk: none.

### R2 — The `sources` event (S)
- files: `api/app/schemas/chat/chat.py` (change: `SourceItem`, `SourcesEvent`), `api/app/services/chat/chat.py`
  (change: `ChatService.sources(answer, chunks) -> list[SourceEntry]`, delegating to `list_sources`),
  `api/tests/unit/test_chat_service.py` (change: one test of it), `api/app/routers/chat.py` (change:
  keep the pieces of the answer, after the loop yield `sources` from `service.sources("".join(pieces), turn.chunks)`,
  then `done`; the error path returns before it; docstrings name the event), `api/openapi.json` (regenerated),
  `api/tests/integration/http/test_http_chat_stream.py` (change), `api/tests/utils/chat.py` (change only if a second
  chunk helps the test).
- layer: service, schema, router. The route reaches the rule only through the injected service: a router may not
  call into `app.services` (`tests/unit/test_routers_use_service_providers.py`). `SourceItem` reads a `SourceEntry` by
  `from_attributes`, as `SearchResult` does.
- test: the two tests that assert the whole event list get the new `sources` entry (assertions extended, none removed);
  a new case: two chunks of one section and one of another give two entries in order; the model replying "not found in
  the docs" with chunks present gives `[]`; the error test already asserts the exact list, so it proves AC5.
- executed how: `uv --directory api run pytest tests/integration/http/test_http_chat_stream.py`, then
  `uv --directory api run pytest tests/unit/test_openapi_stale.py tests/unit/test_routers_use_service_providers.py
  tests/unit/test_chat_service.py`.
- risk: none.

### R3 — ADR and docs (S)
- files: `docs/decisions/ADR-122-chat-sources-event.md` (new), `docs/ARCHITECTURE.md`, `docs/DOMAIN_GLOSSARY.md`,
  `docs/RUNBOOK.md`, `docs/features/RAG-4.3/spec.md` (ACs checked).
- test: none. executed how: the commands written there are the ones R4 ran.

### R4 — Run it and record the evidence (S)
- files: none committed.
- how: `docker compose up -d --build api ingest` (RUNBOOK). If `documents` is empty, `./fetch-corpus.sh` and
  `--publish-corpus` as the RUNBOOK says. Sign in as the seeded client, then `curl -N` the stream with (a) a question
  the docs cover: `sources` lists real files and headings, compared with `POST /search` for the same question (AC1 to
  AC3); (b) an off-topic question: not found, `[]` (AC4). `docker compose logs api` is searched for a source path of
  the answer, a distinctive phrase of the question and one of the answer: no match (AC6).
  Tokens and the password are `<redacted>` in the PR body (the repo is public).
- gate: also `ruff check`, `ruff format --check`, `mypy`, full `pytest`. Docker or Ollama unavailable: AC1 to AC4 go
  under "Not verified" and the task is not called done (B1). AC5 stays proved by R2's test.

## Docs to update in this PR
- [ ] docs/features/RAG-4.3/spec.md (acceptance criteria checked off)
- [ ] docs/ARCHITECTURE.md: key flow "Chat" (the `sources` event); "Planned" keeps only storage (4.4)
- [ ] docs/DOMAIN_GLOSSARY.md: new line "Source entry" (`SourceEntry`: one file and heading path listed in the
      `sources` event, one per distinct pair), apart from "Source" (one `ChatMessageSource` row per chunk, unchanged);
      "Chat stream" gains `sources`
- [ ] docs/RUNBOOK.md: the `sources` event in the `curl` note
- [ ] docs/decisions/ADR-122: the event shape, sent after the tokens, empty for not found, every chunk given (not
      cited ones), one entry per file and heading path; 4.4 stores the chunk ids and writes none when the list is empty;
      rejected: sources before the tokens, model citations, one entry per chunk with id and distance

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| qwen3:8b words its refusal differently | an off-topic answer still lists sources | R4(b); if so, report it and leave the fix to 4.5 |
| All 5 chunks are listed though the answer used one | the list reads as noise | R4(a); recorded as a limit in ADR-122 |
| The corpus is not ingested on this machine | AC2 shown on fake data only | count `documents` first |

## Assumptions
- Spec open questions 1 to 3 are answered as written there; 1 and 2 need the maintainer's eye at approval.
- Estimates: all S; well under a day. No dependency is added (C2) and no auth decision is made (F2).
