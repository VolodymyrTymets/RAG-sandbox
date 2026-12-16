# RAG-5.5 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr · 2026-12-16

Pattern followed: `api/app/core/events/` and `api/app/core/queue.py` (an outside service behind a protocol in `core/`,
built in `create_app`, given to routes by `app/dependencies.py`, faked in `tests/utils/`).

## Contract changes
- boundary: none in the API (`openapi.json` and the SSE events are unchanged). New settings `LANGFUSE_BASE_URL`,
  `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`: all unset means tracing is off.
- data: new Docker volumes for Langfuse; no change to the app's database. Rollback: unset the settings, stop the
  `tracing` services and remove only the Langfuse volumes by name. Never remove all of the project's volumes at once:
  that would delete `pgvectordata` (the corpus and the chats).
- generated output: `api/uv.lock` through `uv add` (never by hand).
- dependency: `langfuse>=5.3,<6` (approved 2026-12-16). It needs server >= 4.59. It brings OpenTelemetry packages.

## Requirements (ordered, each independently verifiable)

### R1 — Langfuse server in compose, off by default, memory measured (M)
- files: `docker-compose.yml` (services under profile `tracing`: web, worker, their own Postgres, ClickHouse, Redis,
  MinIO; pinned image tags, `TELEMETRY_ENABLED=false`, sign-up and onboarding calls off, ports on 127.0.0.1 only, only
  web published), volumes `langfuse_pgdata`, `langfuse_clickhousedata`, `langfuse_clickhouselogs`,
  `langfuse_redisdata`, `langfuse_miniodata`; all but web on a network with `internal: true`;
  `.env.langfuse.example` (new: placeholder secrets and `LANGFUSE_INIT_*` org, project, keys, user), the root
  `.gitignore` (add `.env.*` and `!.env*.example`), `set-ports.sh` (the Langfuse host port, 3030 by default; 3000 is the client's)
- layer: development stack
- networks: `langfuse-web` joins both the internal network and `my_network` (so `api` can reach it)
- confirm: `docker-compose.yml` is "ask first" in `protected-paths.md`: the maintainer confirms before it is edited
- **hand-off (maintainer):** the agent may not write `.env.*` files. It stops after writing `.env.langfuse.example`;
  the maintainer copies it to `.env.langfuse` and fills it in. The same step goes into the RUNBOOK
- test: `tests/e2e/test_set_ports_script.py` — the new port moves with the others
- executed how: `docker compose --profile tracing up -d`, all healthy; sign in to the UI; `docker stats` of each
  service idle and after 10 chats with both Ollama models loaded; macOS memory pressure noted. A plain
  `docker compose up` starts no Langfuse service, also with no `.env.langfuse` file. Evidence:
  `git check-ignore -v .env.langfuse` matches and `git check-ignore .env.langfuse.example` does not; a log excerpt or
  the running environment of web and worker showing telemetry off; `docker network inspect` showing the internal
  network; any outbound connection attempt seen in the logs during the 10 chats.
- **stop rule:** if a container is OOM-killed, or the machine swaps so that a chat answer takes more than twice as long
  as without tracing, stop and report (P4). Do not go on to R2.

### R2 — Settings and the tracer seam (M)
- files: `app/core/tracing.py` (new: `ChatTracer` / `ChatTrace` protocols, `NoopTracer`, `LangfuseTracer`),
  `app/config.py` (the three settings), `app/main.py` (build in `create_app`, shut down in the lifespan with a bounded
  wait), `app/dependencies.py` (`get_tracer`), `pyproject.toml`, `tests/utils/tracing.py` (new: `FakeTracer`),
  `.env.development.example`
- layer: `core/`
- rules: all three set or none; the host of `LANGFUSE_BASE_URL` is one of `localhost`, `127.0.0.1`,
  `host.docker.internal`, `langfuse-web`, otherwise the boot fails (the SDK's own default is the cloud); the SDK is
  given the values explicitly and is not built at all when they are unset.
- test: `tests/unit/test_config.py` — off by default, partial set and a cloud host refused, the message carries no
  value; `tests/unit/test_tracing.py` — the Langfuse tracer makes the expected observations on a fake client
- **hand-off (maintainer):** before the runs with tracing on, the agent stops; the maintainer adds the three
  `LANGFUSE_*` lines to `api/.env.development`, with the keys of `LANGFUSE_INIT_*`. The same step goes into the RUNBOOK
- executed how: API boots with and without the settings; with a cloud URL it exits with the message
- **pass/fail:** `fastapi` already depends on `opentelemetry-api`, so the SDK must not take the global tracer
  provider. Record what the installed source does; give it its own provider. R3 checks that only chat spans arrive.

### R3 — One trace per chat request (M)
- files: `app/routers/chat.py`, `app/services/chat/chat.py` (a `prompt(question, chunks)` accessor over
  `build_messages`, so the trace shows what the model gets)
- layer: router (tracing is around the request; `ChatService` and the eval stay untraced, so scores cannot move, P2)
- how: manual observations, no LangChain callback (that would need the `langchain` package too). A `yield` dependency
  gives the route a holder and ends the trace on every path; the trace itself is created only when retrieval starts,
  after `require_session`, so 401, 404 and 422 leave none. Root `chat` (input question, output answer; account id and chat id as
  metadata) > `retrieval` (chunk ids, file, headings, distance, text) > `generation` (model, prompt, answer, time of
  first token). Failures set the level to error.
- test: `tests/integration/http/test_http_chat_stream.py` — with `FakeTracer`: answered, not found, retrieval 503,
  model failure, disconnect, 401/404/422 give the traces of the spec's edge cases; events and stored turn are unchanged
- executed how: real stack, signed-in `curl` of the chat stream (an on-topic and an off-topic question), then the traces
  read back through the Langfuse API, which returns only `chat` with its `retrieval` and `generation` children, and
  seen in the UI (screenshot); repeated with Langfuse stopped
- risk: the `yield` dependency's exit must run after the stream, not before; the disconnect test proves it

### R4 — p95 and the docs (S)
- files: the docs below
- test: none (docs)
- executed how: the browser's network panel, recorded while the trace and p95 views are open, shows requests to the
  Langfuse port on 127.0.0.1 only (turn off any UI analytics that shows up); after at least 20 chats, the p95 latency
  of `chat` traces is read in the Langfuse UI (screenshot), and
  the RUNBOOK steps are followed once from empty Langfuse volumes. Removing them needs the maintainer's explicit
  confirmation in the same message (C4); only the five named volumes are removed

## Docs to update in this PR
- [ ] docs/features/RAG-5.5/spec.md (criteria checked off)
- [ ] docs/decisions/ADR-132-local-langfuse-tracing.md (version, opt-in, manual spans, full text, host list, memory)
- [ ] docs/ARCHITECTURE.md (stack, boundary API to Langfuse, chat flow, planned list)
- [ ] docs/RUNBOOK.md (start, sign in, read p95, stop, wipe the Langfuse volumes by name only)
- [ ] docs/EVALUATION.md (where p95 comes from), docs/DOMAIN_GLOSSARY.md (Trace, Observation)

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| Six more services do not fit 16 GB next to 6.3 GB of models and a 7.75 GiB Docker VM | ticket cannot be done as chosen | R1, before any code |
| Trace text includes users' questions, kept without expiry | personal data outside the app's soft delete | accepted by the maintainer; written in ADR-132 |
| RAG-5.4.a is unmerged and edits the same docs | merge conflicts; ADR number 131 is taken | use 132; rebase after it merges |

## Assumptions
- Branch `feat/RAG-5.5-langfuse-tracing` from `main`, in this worktree.
- Langfuse gets its own Postgres and Redis, so the app's data and the arq queue are not touched.
- The secrets in the example file are placeholders for a local stack; the real file is git-ignored (A6).
- No CI change (T4): tests use `FakeTracer` and need no Langfuse.
- The latency of a trace is the whole request: retrieval plus the full streamed answer.
