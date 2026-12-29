# RAG-7.2 — Upload page in the admin UI

## Problem
An admin can add a Markdown document only by calling `POST /api/v1/documents` by hand (RAG-7.1, ADR-152). The web client has no page for it, and it cannot even tell an admin from a client: `GET /account` returns the id, dates and profile, no role, and the access token carries no role claim.

## Goal / business value
Goal 1 (learn and practise RAG): the whole ingestion flow is reachable from the browser, which 7.3 (re-run the eval after an upload) and 7.4 (end-to-end test) need. No eval score moves (P2): the eval ingests the corpus folder only.

## Scope
- in: a page `/upload` in `client/` where an admin picks one `.md` file and sends it; the upload goes browser → Next.js server (Server Action) → `POST /api/v1/documents`, the token never reaches the browser (ADR-116); fixed messages for each outcome (accepted, not an admin, expired session, bad name or text, too large, bus down, API unreachable), a small browser-side check of name and size, and an `error.tsx` boundary for a failed action call; a link to the page on the chat page for admins only; `roles` added to `GET /account` so the client can show that link (additive, a hint only: the API still decides, 403 for a client); `experimental.serverActions.bodySizeLimit` raised so a 1 MiB file fits; docs, ADR-153, OpenAPI.
- **out (explicit):** listing, downloading, deleting or replacing-with-confirmation of uploads (no API route exists); several files per call, drag and drop, progress bar; a "chunks are ready" status (the API answers 202 and has no status route); any other admin screen; non-Markdown formats; per-document visibility; a change to the upload route, its limits or `ingest`; automated tests of pages and Server Actions beyond what `lib/*.test.ts` can reach (ADR-116 says the client has none for them).

## Acceptance criteria
- [ ] AC1 Given a signed-in admin, when the chat page loads, then it shows a link to `/upload`; given a client, it does not.
- [ ] AC2 Given an admin on `/upload`, when it picks a valid `.md` file and sends it, then the page says the file was accepted as `uploads/<name>.md` and will be searchable in a moment, and `docker compose logs ingest` shows it stored.
- [ ] AC3 Given a client that opens `/upload` or posts to its action directly, then it sees "only for admins" (403 from the API) and nothing is stored.
- [ ] AC4 Given no session, `/upload` redirects to `/sign-in`; given an expired one, to `/session/expired`.
- [ ] AC5 Given a bad file (no file, not `.md`, a path or space in the name, blank, over 1 MiB, not UTF-8), then a fixed message, no stack and no file text, and nothing is sent when the page or the action can see it is bad before the call (a file over 2 MB with JavaScript off gets Next's own generic error response, an accepted gap).
- [ ] AC6 Given the API answers 503 or cannot be reached, then the message says to try again and that a repeat is safe.
- [ ] AC7 Given `GET /account`, then `roles` lists the account's role values (`"ADMIN"`, `"CLIENT"`, sorted); `api/openapi.json` is regenerated; the API tests, `uv --directory api run ruff check .`, `ruff format --check .`, `mypy`, `pnpm --dir client lint`, `pnpm --dir client exec tsc --noEmit`, `test` and `build` pass.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| Same name uploaded twice | accepted both times; the second replaces the first's chunks (ADR-121); the page says so only in its help text | ADR-152 |
| File of exactly 1 MiB | accepted: the action body limit is set above it for the multipart overhead | assumption |
| A name with a path, a space, a leading dot or `.MD` | refused by the page with a fixed message before anything is sent (the API's name rule, as given; no base-name rewriting) | assumption |
| File over 2 MB with browser JavaScript off | Next rejects it before the action runs and answers with its own generic error; with JavaScript on the page check stops it first and `error.tsx` covers a failed call | accepted gap |
| Admin demoted after the page loaded | the API answers 403, the page shows "only for admins" | API is the authority |
| Slow Ollama / `ingest` stopped | the page still says accepted (202); the RUNBOOK says where to look | RAG-7.1 |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | How does the client know the role? | add `roles` to `GET /account` (additive); no claim in the token, so a role change shows at once | yes (auth surface, F2) |
| 2 | Server Action or route handler for the upload? | Server Action: it is the pattern of the sign-in form and the memory delete, works without client JS, and the body limit is one config line | no |
