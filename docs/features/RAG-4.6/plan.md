# RAG-4.6 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr - 2026-12-10

Approvals needed with this signature:
1. One new runtime dependency, `react-markdown` 10.1.0 (MIT), with its sub-packages (C2).
2. Token refresh in the web client (auth change, F2), with a 10 s in-memory reuse of the new pair (see R1).
3. Two ADRs, 125 and 126; ADR-116 is marked amended.
4. One draft PR that is more than a day of work (F2): the chat page and the refresh together (R1 could be its own PR).
5. Exception to ts-core 8: module-level refresher state in `client/lib/refresh.ts`, with a `WHY:` citing RAG-4.6 and ADR-126.

Pattern followed: `client/app/actions/auth.ts` with `client/lib/api.ts` and `client/lib/auth-response.ts` (ADR-116: the
Next.js server calls the API, tokens stay in httpOnly cookies, parsing is pure code in `lib/` with `node:test`).
New, so it needs an ADR (D1): a Route Handler that passes a stream through, and a token refresh in `proxy.ts`.
Branch: `feat/RAG-4.6-chat-page`. One ticket, one draft PR.

## Contract changes
- boundary: no API change, `api/openapi.json` untouched. The client starts using `POST /chat/stream`, `GET /chat/sessions`,
  `GET /chat/sessions/{id}/messages` and `POST /auth/refresh` (header `x-refresh-token`).
- new browser contract: `POST /api/chat/stream` on the Next.js server, body `{question, session_id?}`, answers the API's
  event stream unchanged. Errors: 401, 403 (other origin), 404, 422, 503, with no API body passed on.
- cookies: same names; `rag_access` now lives 14 minutes, one less than the token, so it is renewed before the API refuses it.
- data: none. Generated output: `client/pnpm-lock.yaml`, by `pnpm --dir client add react-markdown@10.1.0`.

## Requirements (ordered, each independently verifiable)

### R1 — Renew the session with the refresh token (M)
- files: `client/lib/refresh.ts` (new: pure; `createRefresher(callApi, now)` returns one function that answers
  `refreshed(tokens) | rejected | unavailable`; calls with the same refresh token share one request, and a success is
  reused for 10 s), `client/lib/refresh.test.ts` (new), `client/lib/cookie-names.ts` (change: cookie options and lifetimes
  move here so `session.ts` and the proxy share them), `client/lib/session.ts` (change), `client/proxy.ts` (change),
  `client/app/actions/auth.ts` (change: sign-out with an unrenewable session shows the existing notice),
  `client/app/page.tsx` (change: no access token but a refresh cookie shows "server not reachable", it does not clear the session).
- layer: library code and the proxy.
- behaviour: no access cookie and a refresh cookie → refresh (never on a POST to `/sign-in`). `refreshed`: set both cookies
  on the response and on the request being forwarded; a GET of `/sign-in` goes to `/`. `rejected` (401): delete both; `/`
  goes to `/sign-in`, `/api/chat/*` answers 401. `unavailable` (network, other status, bad body): keep cookies;
  `/api/chat/*` answers 503, pages render. Matcher: `/`, `/sign-in`, `/api/chat/:path*`.
- test: `refresh.test.ts` with a fake `callApi` and clock: one call for concurrent requests, reuse inside 10 s and a new
  call after, 401 → rejected and not cached, thrown error and 500 → unavailable and not cached.
- executed how: curl the client with only a `rag_refresh` cookie (from `POST /auth/sign-in` on the API, kept in the
  scratchpad): 200, two `Set-Cookie`; ten parallel requests give one refresh in the API log; a bad refresh token → sign-in.
  Sign out in that state and check the response ends with both cookies deleted. With only `rag_refresh` and a valid
  `Origin`, `curl -N` `POST /api/chat/stream` gives 200, the stream and two `Set-Cookie` (run once R3 exists). With the `api`
  container stopped: `/` shows "server not reachable" and deletes no cookie (screenshot), and the stream route answers 503;
  `api` is started again afterwards.
- first, before other R1 code, under `next dev` in the client container: ten parallel requests with one refresh token
  must give one refresh call. The Next docs say `proxy.ts` "should not attempt relying on shared modules or globals"
  (`proxy.md`). If they give more than one call, stop and report (B4); no other design is improvised. ADR-126 quotes this.
- risk: whether Next lets the sign-out deletion override the proxy's cookies, and whether `proxy.ts` can import the fetch
  helper (`server-only`). Both are the first thing run in R1; if the helper fails there, the proxy does its own `fetch`.

### R2 — Pure chat logic (M)
- files: `client/lib/chat-stream.ts` (new: incremental server-sent-event parser → `token | sources | done | error`),
  `client/lib/chat-response.ts` (new: type guards for the two chat lists), `client/lib/chat-state.ts` (new: reducer over
  messages, discriminated union of `streaming | complete | failed`), and one `.test.ts` for each.
- layer: library code, no Next imports.
- test: chunks cut at any byte, CRLF, comment pings, unknown events, bad JSON; wrong shapes give `null`; every reducer
  transition, and a stream that ends with no `done` becomes `failed`.
- executed how: `pnpm --dir client test`, `lint`, `tsc --noEmit`.

### R3 — The stream route (S)
- files: `client/app/api/chat/stream/route.ts` (new), `client/lib/chat-request.ts` (new: the pure `Origin`/`Host` and
  body checks), `client/lib/chat-request.test.ts` (new).
- layer: Route Handler.
- behaviour: refuse a missing or foreign `Origin` (host must equal `Host`, 403) and a body that is not
  `{question: string, session_id?: string}` JSON (422); read the access cookie (401); call the API with `request.signal`,
  so leaving the page stops the model; answer with the upstream body, `content-type: text/event-stream`,
  `cache-control: no-cache, no-transform` (no compression or buffering). Logs: status and error class only (D8).
- test: `chat-request.test.ts`: missing and foreign `Origin`, a body that is not JSON, a wrong type, an extra field, an
  empty and a 2001-character question. The route itself has no test runner and is run by hand.
- executed how: `curl -N` with the cookie: tokens arrive over time, not at once; 401, 403, 422 cases; stopping curl
  shows the request cancelled in the Ollama log.

### R4 — The chat page (L)
- files: `client/app/page.tsx` (change: loads the account, the chats and, with `?chat=<id>`, all its messages, behind
  `Suspense`), `client/app/chat/chat-view.tsx` (new, client: sidebar, thread, composer, `fetch` of R3),
  `client/app/chat/message-list.tsx`, `client/app/chat/answer-markdown.tsx` (new: `react-markdown`, `img` disallowed, no
  raw HTML plugin, links `rel="noreferrer"`), `client/app/globals.css` (change: the chat colours and answer styles),
  `client/package.json` and lockfile (dependency).
- layer: page and components.
- behaviour: AC1 to AC7. Opening a chat and "New chat" use `next/link` (changed during implementation: lint refuses a plain
  `<a>`); each server render has its own key and the view aborts its running answer when it is hidden or unmounted;
  after the first `done` the address becomes `?chat=<id>` with `history.replaceState` and the chat joins the list without
  a reload. A 401 from the route goes to `/session/expired`. Mid-stream failure keeps the partial text, marked not saved,
  and puts the question back in the composer. A `?chat=<id>` the API answers 404 shows "That chat was not found." with a
  "New chat" link and no composer.
- test: logic is in R2; `client/` has no component test library and none is added.
- executed how: in Chrome against the running stack (client rebuilt with `docker compose up -d --build
  --renew-anon-volumes client`, confirmed by the person first (C4): it replaces only the client's `node_modules` and
  `.next` volumes): an on-topic question, an off-topic one, a follow-up, reload,
  open an old chat, new chat, sign out. The person signs in, unless they ask me to type the seeded development password.
  Failure runs, each with a screenshot: `?chat=` with another account's chat and with a made-up id; Ollama quit before a
  question (503); Ollama quit during an answer (`error` event) and the `api` container stopped during one (cut stream):
  partial text marked not saved, question sendable again; an empty and a 2001-character question send no request (checked
  in the network list); Enter during a streaming answer sends nothing. Ollama and `api` are started again afterwards.
  P1 and XSS check (AC3): ask the model to repeat word for word `![x](http://example.invalid/x)`, `<img src=
  "http://example.invalid/y">` and `[x](javascript:alert(1))`; if it will not, insert one assistant `chat_messages` row
  with that text into a test chat of the local database. Screenshot, and a network list with no `example.invalid` request.
  Token check (AC11): `document.cookie` in the console shows neither cookie; both are listed as `HttpOnly`.
- risk: React state kept by Cache Components across navigations (a key per server render and an abort on hide; checked in the run).

### R5 — Documents (S)
- files: `docs/decisions/ADR-125-chat-page-stream-and-markdown.md`, `ADR-126-client-token-refresh.md` (new),
  `ADR-116` (status: amended by 126), `docs/ARCHITECTURE.md`, `docs/DOMAIN_GLOSSARY.md`, `docs/RUNBOOK.md`.
- executed how: read through; every command in the RUNBOOK change is one that was run.

## Docs to update in this PR
- [ ] spec.md (criteria checked off)
- [ ] ARCHITECTURE.md (client row, Boundaries table, flows 1 and 5, planned list)
- [ ] DOMAIN_GLOSSARY.md (chat page; session cookies renewed)
- [ ] ADR-125, ADR-126, ADR-116 status
- [ ] RUNBOOK.md (renewing the client's `node_modules` after a new package, and that only those and `.next` are lost)

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| The Next docs warn against shared state in `proxy.ts`; if it is not shared, a rotated token is used twice | random sign-outs | the first step of R1: ten parallel requests |
| The in-memory reuse works in one Next process only, and lets the old token fetch the new pair for 10 s | fine for the local dev server; wrong for several instances | stated in ADR-126 as its revisit trigger |
| The stream is buffered by Next | no visible streaming, AC1 fails | `curl -N` in R3, before any UI |
| Model text carries a remote image or script link | data leaves the machine (P1) or XSS | an answer-text check in R4: `![x](http://example.invalid/x)`, `<img>`, `javascript:` link |
| More than a day of work (F2) | late PR | R1 and R2 stand alone; stop and report if R1 grows |

## Assumptions
- One refresher per Next.js server process (shared module state, a named exception to ts-core 8, recorded in ADR-126); the stack runs one client container (P4: no new service, no new model; the
  server memory change is a few strings).
- The proxy is the only place that refreshes, so no page, action or route needs its own renewal.
- The 100 most recently used chats are enough for the list.
- English strings written in place, as the sign-in page does (D7).
- Fonts stay Geist, as the client has them; the design's Inter is not added.
