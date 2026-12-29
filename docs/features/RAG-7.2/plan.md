# RAG-7.2 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr · 2026-12-29

Pattern followed: the memories feature of RAG-6.13. `client/app/memories/page.tsx` (server-rendered page, real session check, `Problem` and notice components), `client/app/memories/load-memories.ts` (server-only loader with a result union), `client/app/actions/memories.ts` (Server Action that checks the session itself, redirects with `?notice=`), `client/lib/memories.ts` (parsing and form-field checks, tested by `node:test`). For the API half: `AccountResponse` and `AccountRoleService.get_account_roles`.

## Contract changes
- boundary: `GET /api/v1/account` gains `roles: ["ADMIN" | "CLIENT", …]` (the `AccountRoleType` values, sorted). Additive; the only consumer is `client/lib/auth-response.ts` (parser updated here). The client page uses it to show a link only; every route still checks the role itself.
- boundary: the client calls the existing `POST /api/v1/documents` unchanged.
- data: none. No migration.
- generated output: `api/openapi.json` via `uv --directory api run python -m app.cli --export-openapi`.
- config: `client/next.config.ts` gets `experimental.serverActions.bodySizeLimit: "2mb"` (nested under `experimental`, checked in the bundled docs) (action requests default to 1 MB; the API accepts 1 MiB plus multipart overhead). Verify the exact key in `client/node_modules/next/dist/docs/01-app/03-api-reference/05-config/01-next-config-js/serverActions.md` before writing it (AGENTS.md).

## Requirements (ordered, each independently verifiable)

### R1 — `roles` on `GET /account` (S)
- files: `api/app/schemas/auth/account.py` (change: `roles: list[AccountRoleType]`), `api/app/routers/account.py` (change: inject the existing `get_account_role_service`, read `get_account_roles`, sort, and build the response with the roles: `model_validate(account)` alone fails once `roles` is required, because `Account` has no such attribute), `api/openapi.json` (regenerated).
- layer: schema + route + service (api-conventions: services flush, routes commit; read only here).
- test: `api/tests/integration/http/test_http_account.py` (existing file; its exact key-set assertion gains `roles`) — an admin gets `["ADMIN"]`, a client `["CLIENT"]`, an account with both gets both sorted (`get_account_roles` has no ORDER BY); the old fields are unchanged; a deleted account is still 401.
- gates: `uv --directory api run ruff check .`, `ruff format --check .`, `mypy`, then `pytest tests/integration/http/test_http_account.py tests/unit/test_openapi_stale.py`, each on its own.
- executed how: sign in as `admin+d1@example.com` and `client+d1@example.com`, `curl /api/v1/account`, read `roles`; this also confirms which roles the seeded admin holds.
- risk: a hand-built `AccountResponse` elsewhere (tests, eval) now misses a field → grep before editing.

### R2 — the client reads the role (S)
- files: `client/lib/auth-response.ts` (change: `AccountSummary` gets `isAdmin: boolean`, parsed from `roles`; a body without `roles` means not admin; values are `"ADMIN"`/`"CLIENT"`), `client/lib/auth-response.test.ts` (change).
- layer: client lib (pure parsing, `unknown` until checked, ts-core 3).
- test: `node:test` cases: admin, client, both roles, missing/odd `roles` → not admin, and an admin with a `null` profile (roles parsed before `parseAccount`'s early return for a null profile) → `isAdmin: true`.
- executed how: `pnpm --dir client test`.
- risk: none.

### R3 — upload helpers and the Server Action (M)
- files: `client/lib/documents.ts` (new: `UPLOAD_MAX_BYTES` 1_048_576, `UPLOAD_NAME` (the API's pattern `^[A-Za-z0-9][A-Za-z0-9._-]{0,99}\.md$`), `uploadFileFrom(formData)` → `{kind:"file", file, name} | {kind:"refused", notice}` checking it is a `File`, its name matches `UPLOAD_NAME` as given (no base-name rewriting: a name with `/`, `\`, a space or `.MD` is refused), size > 0 and ≤ limit; `noticeForStatus(status, errorType)` → a key of a fixed table with a default key for any unknown status or type; `doneName(value)` → the name only if it matches `UPLOAD_NAME`), `client/lib/documents.test.ts` (new), `client/app/actions/documents.ts` (new, `"use server"`: session check as `deleteMemory`, forward the file as multipart with `apiFetch("/documents", {method:"POST", body})`, map 202 → `/upload?done=<name>`, 401 → `/session/expired`, others → `/upload?notice=<key>`, unreachable → notice; log the status only, never the body or file text, D8), `client/next.config.ts` (change: body limit).
- layer: Server Function + lib, as `actions/memories.ts`.
- test: `lib/documents.test.ts` — table cases with an expected result each: `a.md` accepted; `a.MD`, `../a.md`, `a/b.md`, `a b.md`, a 101-character stem refused as name; empty and 1 MiB + 1 refused as size; 1 MiB accepted; not a `File` refused; status table: 422 with `document_name_not_allowed`, `document_not_utf8`, `document_has_nul`, `document_empty`, 413, 403, 503, 500 and an unknown 422 type (default notice); `doneName` accepts `a.md` and rejects `<b>x</b>.md` and a long text.
- also in R3: a minimal `client/app/upload/page.tsx` with only the plain form (session check, no role gating yet), so the action can be run on its own: upload the 1,048,576-byte and 1,048,577-byte files in Chrome first (the riskiest check). R4 replaces it with the full page.
- executed how: that minimal page in Chrome as the seeded admin, plus `pnpm --dir client exec tsc --noEmit`, `lint`, `test`.
- risk: the 1 MB cap (see Risks). Next rejects a body over the cap (2 MB here) before the action runs, so the action cannot answer it: R4 adds a size check in the browser and an `error.tsx` fallback. Without browser JavaScript a file over 2 MB gets Next's own generic error response (an MPA action that exceeds the limit is rethrown before the page renders, `action-handler.js`), not a fixed message; that case is an accepted gap stated in the spec.

### R4 — the page and the entry link (M)
- files: `client/app/upload/page.tsx` (R3 made it minimal; here: real session check, role gating, `Problem` for unreachable/unexpected, notice and done messages from fixed tables, a `<form action={uploadDocument}>` with `<input type="file" name="file" accept=".md,text/markdown" required>` and a submit button, help text (one file, `<name>.md`, up to 1 MiB, same name replaces; searchable after the `ingest` service has read it), `client/app/upload/upload-form.tsx` (new Client Component, the only one on the page: checks the chosen file's name and size with `lib/documents.ts` before submit and shows the same fixed notices; the form still posts without JavaScript), `client/app/upload/error.tsx` (new: a client-side error boundary, so it covers only a failed action call with JavaScript on; fixed "could not send the file" text with a link back), `client/app/upload/load-upload.ts` (new, server-only: reads `/account`, returns `ok | not-admin | expired | unreachable | unexpected`), `client/app/chat/chat-view.tsx` (change: a link "Add a document" when `isAdmin`), `client/app/page.tsx` (change: pass `isAdmin`), `client/proxy.ts` (change: `/upload` joins the matcher and the signed-out redirect, as `/memories`).
- layer: page + loader + proxy, as the memories page.
- test: none automated for pages (ADR-116); the logic is in R2/R3's tested libs.
- executed how (Chrome, `docker compose up -d --build api ingest client`, a screenshot or the printed output for each; each row is one run on its own):
  - AC1/AC2: seeded admin sees the link, `/upload`, picks a small `.md` with a unique phrase, submits → accepted message with the name; `docker compose logs ingest` shows `stored uploads/<name>: chunks=1`; `POST /search` returns the phrase.
  - AC1/AC3: seeded client: no link; `/upload` shows "only for admins"; the action replayed with the client's cookies (curl with the form fields) → the same notice, no new `File` row (psql count) and no `ingest` line.
  - AC4: signed out → `/sign-in`; an invalid access cookie with a refresh cookie gone → `/session/expired`.
  - AC5, browser check on: a `.txt`, a name with a space, a blank file, a non-UTF-8 `.md`, a 1,048,576-byte file (accepted), a 1,048,577-byte file (fixed message from the page).
  - The two 3 MB rows run against `pnpm --dir client build` and `start`, not the dev server (which adds an error overlay and stack traces); otherwise `verification.md` says the result is from development mode, and the JavaScript-off response is also checked for a stack trace.
  - AC5, browser check bypassed (JavaScript on, the submit check removed in DevTools): the 1,048,577-byte file → the action's own size notice; a 3 MB file → `error.tsx` (screenshot).
  - AC5, JavaScript off: a 3 MB file → record the actual response and confirm it holds no file text.
  - Cleanup: every verification upload is named `rag-7-2-check-*.md`; afterwards either leave the rows and list them in `verification.md` (as RAG-7.1 did) or, only after the maintainer confirms the exact SQL (limited to `uploads/rag-7-2-check-%`) just before it runs (C4), soft-delete those `File`, `documents` and `chunks` rows; a soft-deleted name can never be ingested again (ADR-152).
  - AC6: `docker compose stop kafka`, upload → the retry-safe message; start it, repeat the same upload → accepted. `docker compose stop api`, submit from the open page → the unreachable message.
- risk: a page that shows its own 403 message must not render the form for a client (the loader decides from `isAdmin`; the API still refuses a forced post).

### R5 — docs and ADR (S)
- files: `docs/decisions/ADR-153-upload-page-and-roles-on-account.md` (new), `docs/ARCHITECTURE.md`, `docs/DOMAIN_GLOSSARY.md`, `docs/RUNBOOK.md`, `docs/features/RAG-7.2/verification.md` (new), spec boxes ticked.
- test/executed: link and wording check by reading; `uv --directory api run pytest tests/unit/test_openapi_stale.py`.
- final gate, each command on its own, output in `verification.md`: `uv --directory api run ruff check .`, `ruff format --check .`, `mypy`, `pytest -m "not db and not redis"`, `pytest tests/integration/http`, `pnpm --dir client lint`, `pnpm --dir client exec tsc --noEmit`, `pnpm --dir client test`, `pnpm --dir client build`.

## Docs to update in this PR
- [ ] docs/features/RAG-7.2/spec.md (acceptance criteria checked off), verification.md
- [ ] docs/ARCHITECTURE.md — client row (the `/upload` page, the `/account` roles), browser-to-Next.js boundary for the upload action, "Planned, not built" (7.2 done)
- [ ] docs/DOMAIN_GLOSSARY.md — Upload page; `roles` hint; Admin row ("sees the upload page")
- [ ] docs/RUNBOOK.md — "Adding a document as an admin": the browser route, the 1 MiB / body limit failure
- [ ] docs/decisions/ADR-153 — roles on `/account` as a UI hint, Server Action for a file upload, body limit

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| Next's Server Action body cap (1 MB default) rejects a file near 1 MiB, with an error page instead of a message | AC5 fails for large files | Do R3's config first, then upload a 1,048,576-byte file and a 1,048,577-byte one in Chrome before writing the rest |
| Showing the link by role is read as access control | a client sees nothing but could post anyway | The action and the page forward to the API, which answers 403; tested in AC3 with a client token |
| An over-cap body never reaches the action | no fixed message, Next's generic error | R4 adds the browser-side check and `error.tsx` (JavaScript on); with JavaScript off the gap is accepted; a 3 MB file is run twice (browser check bypassed, and JavaScript off) |
| Next 16 differences (`cacheComponents`, `<Suspense>` rules, file input in a Server Action form) | page fails to build or render | Read the guide pages named in AGENTS.md first; run `pnpm --dir client build`, not only `dev` |

## Assumptions
- The role comes from `GET /account` (open question 1); if the maintainer prefers a claim in the token, R1/R2 change and the access token format changes (a larger change, so not chosen).
- Success is the API's 202: the page cannot say the chunks exist; it says where to look.
- Same dark styling and Tailwind classes as the memories page; no design reference exists, so no UI reviewer.
- No new runtime dependency (C2): plain `<form>` and `FormData`.
