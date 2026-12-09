# RAG-4.1 — Sign-in page (Next.js)

## Problem
Scope breakdown 4.1, "Sign-in page (Next.js)", done when "Admin and client can sign in and out". The API already has
`POST /api/v1/auth/sign-in` and `/auth/sign-out` (ADR-107, RAG-1.1, closed by RAG-2.6) and a seeded admin and client.
`client/` is still the `create-next-app` scaffold: no account can sign in from a browser, and the chat pages (4.2 to 4.6)
have no session to build on.

## Goal / business value
Ranked goal 3 (delivery speed) is served by the smallest page that unblocks 4.6. Goal 1 (learn) is served by keeping the
session flow plain: Server Actions, cookies, no auth library. Non-negotiable P1 holds: the client talks only to the local API.

## Scope
- in: a `/sign-in` page with email and password; a Server Action that calls `POST /api/v1/auth/sign-in` from the Next.js
  server and stores both tokens in httpOnly cookies; a signed-in home page (`/`) that reads `GET /api/v1/account` and shows
  who is signed in, with a sign-out button; a sign-out Server Action that calls `POST /api/v1/auth/sign-out` and clears the
  cookies; an optimistic redirect in `proxy.ts`; the `API_URL` setting for the client container; ADR-116; docs.
- **out (explicit):** refreshing an expired access token (the 15-minute access cookie expires and the user signs in
  again; 4.2 or 4.6 adds refresh); showing the role (`AccountResponse` has none; adding it is an API change); sign-up, OTP, password
  restore and password change (ADR-107); the chat page and any chat route; any change to `api/` or its OpenAPI file;
  Tailwind design beyond a plain, readable form; i18n (the repo has none, rule D7); new packages; CI files.

## Acceptance criteria
- [x] AC1 Given the seeded admin (`admin+d1@example.com`) and the seeded client (`client+d1@example.com`) with the
      development password, when each submits the sign-in form, then each lands on `/` and sees its own name or email.
- [x] AC2 Given a wrong password or an unknown email, when the form is submitted, then the page stays on `/sign-in` and
      shows one message ("Wrong email or password."), the same for both cases, and no cookie is set.
- [x] AC3 Given a bad body (empty email, malformed email, empty password), when it is submitted, then the form shows the
      field that is wrong and the API is not called for an empty field.
- [x] AC4 Given a signed-in user, when they press "Sign out", then the API refresh token is cleared (`/auth/sign-out`
      returned 204), both cookies are gone, and `/` redirects to `/sign-in`.
- [x] AC5 Given no cookie, when `/` is requested, then the response redirects to `/sign-in`; given a cookie, `/sign-in`
      redirects to `/`.
- [ ] AC6 (HttpOnly shown: `document.cookie` is empty while signed in; SameSite and Secure not read in DevTools) Neither token reaches browser JavaScript: both cookies are `HttpOnly` and `SameSite=Lax` (`Secure` when
      `NODE_ENV` is `production`), and no page, response body or log holds a token or a password (rule D8).
- [x] AC7 When the API is down, the form shows "The server is not reachable." and the error is logged without the body (rule D5).
- [x] AC8 `pnpm --dir client lint`, `pnpm --dir client exec tsc --noEmit` and `pnpm --dir client build` pass; the logic tests
      pass (if the `test` script is approved, see open question 2); the flow was executed in a real browser against the
      running stack, with screenshots (rule B5).

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| Access cookie expired (15 min), refresh cookie still there | `/` redirects to `/sign-in`; the refresh cookie is cleared on the next sign-in | out of scope: refresh is later |
| Sign-out while the API is down | cookies are cleared, the error is shown and logged; the API refresh hash stays until it expires (7 days) | rule D5 |
| Sign-out with an expired access token (401) | cookies are cleared; nothing to revoke from here | this spec |
| API returns 200 with a body that is not `{accessToken, refreshToken}` | treated as an error ("The server answered in an unexpected way."), no cookie set | rule ts-core 3 |
| Two tabs, one signs out | the other gets the redirect on its next request | proxy and the home read |
| A `?next=` style return URL | not supported; always `/` | this spec, smallest page |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Token storage | httpOnly cookies set by Server Actions, API called from the server (answered by the maintainer on 2026-12-09) | No |
| 2 | The client has no `test` script and the command map has no `test (ts)` row | Add `"test": "node --test \"lib/**/*.test.ts\""` (Node's built-in runner, no package) and one command-map row; if declined, AC8's logic tests move to "Not verified" | Yes, at approval |
| 3 | The access cookie lifetime mirrors `JWT_ACCESS_TOKEN_EXPIRES_IN` (15m) by a constant, not by reading the token | Accept the coupling, record it in ADR-116 | No |
| 4 | Home page content | name and email of the account, no role | No |
