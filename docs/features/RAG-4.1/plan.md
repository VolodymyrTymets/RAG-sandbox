# RAG-4.1 — implementation plan

<!-- A human signs the line below to approve. Until then guard-plan-approval blocks writes to code.
     A deliberate exception is signed on that line too, with its reason in place of a name. Only a line
     outside comments and code blocks counts. -->
Approved-by: Volodymyr - 2026-12-09

Approvals needed with this signature (ask-first paths and one rule deviation, so none is decided mid-implementation):
1. `client/package.json`: a `"test": "node --test \"lib/**/*.test.ts\""` script (pointed at the tests, so a host `.next/` is never scanned). 2. `CLAUDE.md`: one `test (ts)` command-map row for it.
3. `client/tsconfig.json`: `allowImportingTsExtensions: true`, only if R0b shows it is needed. 4. `docker-compose.yml`: `API_URL` on `client`.
5. Logging: `client/` has no logger and ts-core 11 forbids `console`; server-side `console.error` with a fixed message and the error
   class only (never a body, token or password) is the client's first logging convention, recorded in ADR-116 as a deviation (TS1).

Pattern followed: none exists in `client/` (still the scaffold), so this is a new pattern and ADR-116 records it (rule D1).
It follows the Next.js guides shipped in `client/node_modules/next/dist/docs/01-app/02-guides/` (`authentication.md`,
`authentication-with-cache-components.md`, `forms.md`) and the repo's `next.config.ts` (`cacheComponents: true`). The API contract it
calls is `api/app/routers/auth.py` and `api/app/routers/account.py`.
Branch: `feat/RAG-4.1-sign-in-page`.

## Contract changes
- boundary: no API change, so `api/openapi.json` is not regenerated. The Next.js server (not the browser) now calls the
  API: client to API is server-to-server through `API_URL`; CORS is not involved.
- new browser contract: cookies `rag_access` (maxAge 15 min) and `rag_refresh` (maxAge 7 days), `HttpOnly`, `SameSite=Lax`,
  `Path=/`, `Secure` only in production. The lifetimes mirror the API defaults (`JWT_*_EXPIRES_IN`); 4.2 and later read the access cookie.
- config: client env `API_URL` (server only, no `NEXT_PUBLIC_`): `http://api:3001` in `docker-compose.yml`,
  `http://localhost:3001` documented for the client outside Docker.
- data: none. Generated output: none.

## Requirements (ordered, each independently verifiable)

### R0 — Spike: two unknowns (S)
- files: none in the repo; scratchpad only.
- behaviour: (a) from the `client` container, `fetch("http://api:3001/api/v1/health/live")` answers 200; (b) `node --test`
  runs a `.ts` file that imports another `.ts` file under Node 24 while `tsc --noEmit` still passes (import with a `.ts`
  extension needs `allowImportingTsExtensions`; with `noEmit` already true it is allowed).
- gate: (a) fails: stop and report (compose service name or port differs). (b) fails: AC8 logic tests go under "Not
  verified" and R1's test file is dropped; the browser run (R5) stays the proof. No tsconfig line is added if (b) fails.

### R1 — Pure parsing and API helper (M)
- files: `client/lib/auth-response.ts` (new: `parseTokenResponse(unknown)`, `parseAccount(unknown)`, `parseFieldErrors(unknown)`,
  `signInMessage(status)` (the API's 401 has one code for a wrong password and an unknown email, so the status is enough); no Next imports), `client/lib/auth-response.test.ts` (new, `node:test`),
  `client/lib/api.ts` (new: `import "server-only"`; `apiFetch(path, init)` reads `API_URL`, throws a named error if unset,
  maps a network failure to `ApiUnreachableError`, never logs a body), `client/tsconfig.json` (change: only if R0b needs
  `allowImportingTsExtensions`; a tightening-neutral line, named in the PR), `client/package.json` (change: `"test": "node --test \"lib/**/*.test.ts\""`, the text signed above).
- layer: library code (`lib/`), the Data Access Layer of the Next guide.
- note: `import "server-only"` relies on Next's built-in alias, so no package is added (C2); no `*.test.ts` may import `lib/api.ts` or `lib/session.ts`, only `lib/auth-response.ts`; `pnpm --dir client build` after R2 checks the import.
- test: `auth-response.test.ts`. `node:test` has no table form (no `test.each`), so the cases are a typed `readonly` array with one
  `test(case.name, ...)` registered per case, the closest match to testing-ts rule 3; assertions use `node:assert/strict`. Cases: an account with `profile: null` and one with `profile.email: null` (the home page shows what it can); a valid token body; a missing field; a numeric token; `null`; 401
  gives the one wrong-credentials message; a 422 body names the field from `details` (`parseFieldErrors`); an unknown status gives the
  generic message. (Built as listed; the "message never contains the input" case was dropped because no function takes the input.)
- executed how: `pnpm --dir client test` (after the maintainer approves the script and the command-map row), `lint`, `tsc`.
- risk: the exact `details` shape of a 422 is read from `api/app/core/errors.py` and a real 422 response in R5.

### R2 — Session cookies and the sign-in action (M)
- files: `client/lib/session.ts` (new: `server-only`; `setSession(tokens)`, `clearSession()`, `getAccessToken()` with the cookie
  options in one place), `client/app/actions/auth.ts` (new: `"use server"`; `signIn(prevState, formData)`: trims and checks
  the email and a non-empty password before any API call, calls `POST /auth/sign-in`, sets cookies, `redirect("/")`;
  returns `{ fieldErrors, message }` otherwise), `client/app/sign-in/page.tsx` (new, Server Component),
  `client/app/sign-in/sign-in-form.tsx` (new, `"use client"`, `useActionState`, `autoComplete`, labelled inputs, a pending state).
- layer: Server Action plus page.
- test: the pure parts are covered by R1; the action is covered by the browser run (R5), as the repo has no component runner and no new package is allowed.
- executed how: R5.
- risk: with `cacheComponents` a `cookies()` read outside `<Suspense>` is a build error; `pnpm --dir client build` catches it.

### R3 — Home, sign-out and the optimistic redirect (M)
- files: `client/app/page.tsx` (change: replace the scaffold; a `<Suspense>` around a component that calls `GET /account` with the
  bearer token; a 401 redirects to `/session/expired`; shows profile name and email, and a sign-out form),
  `client/app/actions/auth.ts` (change: add `signOut()`: `POST /auth/sign-out` with the access token, always `clearSession()`;
  success redirects to `/sign-in`; a non-401 failure is logged without the body and redirects to `/sign-in?notice=signout-failed`,
  which the sign-in page renders as "Signed out here, but the server could not be told. Your session there ends by itself.", rule D5),
  `client/app/session/expired/route.ts` (new Route Handler: deletes `rag_access` and `rag_refresh`, redirects to `/sign-in`; the one
  place a rejected cookie is cleared, since a Server Component render cannot delete cookies), `client/proxy.ts` (new: redirects
  `/` to `/sign-in` without `rag_access`, and `/sign-in` to `/` with it; its matcher leaves `/session/expired` alone; presence check
  only, the home read is the real check),
  `client/app/layout.tsx` (change: title and description, nothing else).
- layer: page, Server Action, proxy.
- test: R5.
- executed how: R5.
- risk: a redirect loop if a cookie exists but is invalid (`/` 401, `/sign-in`, proxy back to `/`). `/session/expired` clears the
  cookies before `/sign-in` is reached, so the proxy sees none; R5 tests it by hand-editing the cookie to garbage.

### R4 — Stack setting, ADR and docs (S)
- files: `docker-compose.yml` (change: `API_URL` on the `client` service), `docs/decisions/ADR-116-client-session-cookies.md` (new),
  `docs/ARCHITECTURE.md`, `docs/DOMAIN_GLOSSARY.md`, `docs/RUNBOOK.md`, `CLAUDE.md` (only the one `test (ts)` command-map row, if approved).
- layer: docs and config.
- test: none; R5 runs the stack with the new value.
- executed how: `docker compose config` shows `API_URL`; R5.
- risk: `docker-compose.yml` is shared by every service; the change is one line under `client`.

### R5 — Run it and record the evidence (M)
- files: none; evidence goes in the PR body.
- behaviour: always run `docker compose up -d --build` after R4 so the `client` service is recreated, and record
  `docker compose exec client printenv API_URL` as the first evidence line (the sign-in writes only the refresh hash of the two
  seeded accounts). Then drive `http://localhost:3000` in a real browser: sign in as admin and as client; wrong password;
  empty fields; sign out; `/` after sign-out; edit the access cookie to garbage and reload; stop the `api` container and submit (AC7), then start it again.
  After sign-in, request `/sign-in` with the cookie and record the redirect to `/` (AC5). Take a page screenshot for AC1 (admin home, client home), AC2 (wrong credentials), AC3 (field error), AC7 (server not reachable) and the sign-out notice (seeded `example.com` data is safe in a public repo). Read the cookie flags in DevTools, and `grep` the client container log for the password and a token.
  Also `curl` the API sign-in to show the request and response the action makes. The repo is public (AGENT_TOOLING): the PR body
  shows the API container's log line for `POST /api/v1/auth/sign-out` with status 204 after pressing "Sign out" (AC4), and
  redacts every token value (`"accessToken": "<redacted, 3 segments>"`), and the cookie screenshot shows only the flag columns.
- gate: Docker or a browser unavailable: AC1 to AC7 go under "Not verified" and the ticket is not called done (rule B1).

## Docs to update in this PR
- [ ] docs/features/RAG-4.1/spec.md (acceptance criteria checked off)
- [ ] docs/ARCHITECTURE.md: the CORS landmine line (CORS now matters only for a direct browser call); the `client/` row (no longer a bare scaffold), the client-to-API boundary (server-to-server), the sign-in flow
- [ ] docs/DOMAIN_GLOSSARY.md: Session cookies (`rag_access`, `rag_refresh`)
- [ ] docs/decisions/ADR-116: tokens in httpOnly cookies set by Server Actions; rejected: browser storage, an auth library. It also records
      the client's first test convention: `node:test` with Node 24 type stripping and a `test` script; rejected: vitest, jest (no new packages); and the `console.error` logging convention (approval 5)
- [ ] docs/RUNBOOK.md: `API_URL`, signing in through the page, the 15-minute limit, and line 42 ("The client has no tests yet") with the new `test (ts)` command

## Risks
| Risk | Impact | Cheapest way to find out early |
|------|--------|-------------------------------|
| The 15-minute access cookie ends the session with no refresh; users meet it during 4.6 testing | Annoying, not wrong; the 4.2 or 4.6 plan must add refresh | Named in the spec as out of scope and in ADR-116; the PR body says so |
| Next 16 differs from my memory (`proxy`, async `cookies()`, `cacheComponents`) | A build error or a stale pattern | Read the guides named above before each file; `pnpm --dir client build` after R2 |
| `node --test` cannot run `.ts` imports without a tsconfig change | No automated test of the logic | R0b |

## Assumptions
- The Docker network name of the API service is `api`, port 3001 (ADR-106, `set-ports.sh`); R0a checks it.
- Cookie lifetimes mirror the API defaults; the API does not return an expiry.
- `AccountResponse.profile` carries name and email (glossary: Profile); R5 shows the real shape and R1's parser follows it.
- Estimates: R0 S, R1 M, R2 M, R3 M, R4 S, R5 M; about a day, so no escalation under F2 for size.
- F2 applies once: a session decision is involved, and the maintainer chose the cookie design on 2026-12-09. Their signature on this plan is the sign-off on ADR-116.
