# RAG-4.5 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr · 2026-12-10

Pattern followed: `RETRIEVAL_TOP_K` (a bounded retrieval setting in `api/app/config.py`, handed to `ChatService` by
`get_chat_service` in `api/app/dependencies.py`, ADR-117) and the existing empty-retrieval path of
`ChatService.stream_answer`, which already yields the not-found text without calling the model.
Branch: `feat/RAG-4.5-no-answer` from `main`.

## Contract changes
- boundary: no route, event or schema change. `POST /api/v1/chat/stream` takes the existing not-found path for more
  questions. `POST /api/v1/search` is unchanged.
- config: new `RETRIEVAL_MAX_DISTANCE`, default 0.55; no change needed in any env file to get it. No new dependency.
- data: none; no migration. generated output: none (`api/openapi.json` unchanged).
- baseline (P2): this is a new frozen setting, set before run 0 exists (5.6), and the only behaviour change here.
  `RETRIEVAL_TOP_K`, the prompt and the model options are not touched.

## Requirements (ordered, each independently verifiable)

### R1 — The setting (S)
- files: `api/app/config.py` (change: `retrieval_max_distance: float = Field(default=0.55, ge=0, le=2, allow_inf_nan=False)`, cosine
  distance runs from 0 to 2), `api/tests/unit/test_config.py` (change), `api/.env.example` and
  `api/.env.development.example` (change: one commented line beside `RETRIEVAL_TOP_K`)
- layer: settings.
- test: `tests/unit/test_config.py`: the default is 0.55; `-0.1`, `2.1` and `nan` are refused; `0` and `2` are taken.
- executed how: `uv --directory api run pytest tests/unit/test_config.py`, then the static gates:
  `uv --directory api run ruff check .`, `... ruff format --check .`, `... mypy` (also after R2).
- risk: none.

### R2 — Refuse when the nearest chunk is too far (S)
- files: `api/app/services/chat/chat.py` (change: `ChatService.__init__` takes `max_distance: float`; `retrieve`
  returns `[]` when the first chunk's `distance > max_distance`, else every chunk; log the distance at info, never
  the question; the "a weak match is 4.5" docstring is brought up to date), `api/app/dependencies.py` (change: pass
  `settings.retrieval_max_distance`), `api/tests/unit/test_chat_service.py` (change),
  `api/tests/integration/http/test_http_chat_stream.py` (change)
- layer: service; provider.
- test: unit: too far gives `[]`; exactly the limit keeps; a near first chunk keeps a far second one; no chunk gives
  `[]`; the log line has no question or chunk text. HTTP: a far chunk gives `token` not-found, `sources` `[]`,
  `done`, and the fake model has no call. Wiring: `get_chat_service` called with `Settings(retrieval_max_distance=...)`
  gives a service that refuses a chunk beyond that value (the HTTP tests override this provider).
- executed how: `uv --directory api run pytest tests/unit/test_chat_service.py tests/integration/http/test_http_chat_stream.py tests/integration/http/test_http_search.py`.
- risk: none.

### R3 — Run it on the real corpus and write it down (S)
- files: `docs/decisions/ADR-123-no-answer-distance-limit.md` (new), `docs/features/RAG-4.5/verification.md` (new),
  `docs/ARCHITECTURE.md`, `docs/DOMAIN_GLOSSARY.md`, `docs/RUNBOOK.md` (change), `spec.md` (criteria ticked)
- layer: docs.
- test: none (docs).
- executed how: run the API from this worktree on the host against the running dev database and Ollama,
  `PORT=3101 uv --directory api run poc-base-fast-api` (the running containers belong to the main checkout and are
  not rebuilt or restarted); sign in as a seeded
  client; `curl -N` the four questions of AC5 and "hello" on `/api/v1/chat/stream`; one `POST /api/v1/search`; check
  the server log for AC6. Repeat one off-topic question with `RETRIEVAL_MAX_DISTANCE=2` to show the limit made the
  difference. No ingestion and no migration. Startup runs the seeds, which are expected to find nothing to do (their
  log lines are part of the evidence); sign-in stores a refresh token hash.
- risk: the host run needs `api/.env` to point at the running database; if it does not, the variables are passed to
  the process. If neither works, say so under "Not verified".

## Docs to update in this PR
- [ ] docs/features/RAG-4.5/spec.md (acceptance criteria checked off)
- [ ] docs/ARCHITECTURE.md — flow 5 (the limit), flow 6 ("No threshold (4.5)"), "Planned, not built yet"
- [ ] docs/DOMAIN_GLOSSARY.md — "Distance" (the limit; search stays unfiltered), "Chat stream" if needed
- [ ] docs/RUNBOOK.md — what a "not found" for a covered question means and which setting moves it
- [ ] docs/decisions/ADR-123 — the limit on the nearest chunk, its value, the measurements, rejected: filtering each
      chunk (changes the context of answered questions), a prompt change (P2), a model-based check (6.10), a limit
      on `/search`

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| 0.55 rests on 39 hand-picked questions | a covered question is refused, or an unrelated one is answered | 5.x golden set measures it; the setting moves it without a code change |
| Uncovered questions under the limit still reach the model | P3 rests on the prompt for them ("hello" is answered) | measured: 10 of 10 technical ones were refused by the model |
| 4.4 (in progress) edits `ChatService`, `dependencies.py` and may take ADR-123 | merge conflict, duplicate ADR number | check `main` and open PRs before the branch and before the PR |

## Assumptions
- "Off-topic" means unrelated to the NestJS docs; greetings are not part of the done criterion.
- The distance of the nearest chunk is the only signal; bge-m3 vectors make it comparable between questions only
  roughly, which is why the limit is loose.
- No memory cost (P4): no new service or model.
