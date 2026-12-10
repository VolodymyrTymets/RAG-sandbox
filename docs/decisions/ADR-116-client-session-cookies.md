# ADR-116 — Keep the session in httpOnly cookies set by Next.js Server Actions

- **Date:** 2026-12-09
- **Status:** accepted; amended by ADR-126 (the session is now renewed, and the access cookie lives 14 minutes)
- **Deciders:** maintainer
- **Ticket:** RAG-4.1

## Context
The API signs a user in with `POST /api/v1/auth/sign-in` and returns an access token (15 minutes) and a refresh token (7 days).
`client/` was the `create-next-app` scaffold, so there was no precedent for where a browser app keeps them. Rule F2 sends an auth decision to a human. The
maintainer chose the cookie design on 2026-12-09. The client also had no test runner and no logger.

## Decision
- A Server Action (`client/app/actions/auth.ts`) calls the API from the Next.js server and stores the two tokens in cookies `rag_access` and
  `rag_refresh`: `HttpOnly`, `SameSite=Lax`, `Path=/`, `Secure` only in production. Browser JavaScript never sees a token and the browser never calls the API,
  so CORS does not apply to this client. The server reaches the API through `API_URL`, set in `client/.env.development` for the container (`http://api:3001`, copied from `client/.env.development.example`) and `client/.env` for a host run, as the API does with its two files.
- The cookie lifetimes (15 minutes, 7 days) are constants in `client/lib/session.ts` that mirror the API defaults `JWT_*_EXPIRES_IN`; the API sends no expiry.
- `client/proxy.ts` only checks that the access cookie is present. The real check is the home page asking `GET /account`. A rejected cookie goes to
  `/session/expired`, a Route Handler that deletes both cookies, because a render cannot delete cookies.
- Tests: `node:test` with Node 24 type stripping, run by `pnpm --dir client test` over `lib/**/*.test.ts`. Logic lives in `lib/auth-response.ts`, which imports nothing from Next.
- Logging: the client has no logger, so server code uses `console.error` with a fixed message and the error class, never a body, token or password. This is a
  deviation from ts-core rule 11, approved with the plan.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| Browser calls the API and keeps tokens in memory or `localStorage` | any script on the page can read them (XSS); a reload loses in-memory tokens |
| An auth or session library (for example iron-session) | a new dependency (rule C2), and it hides the flow this project is meant to teach (goal 1) |
| vitest or jest with testing-library | new packages, declined by the maintainer |

## Consequences
- Positive: no token in browser JavaScript; no CORS setting to keep in step for the client.
- Accepted cost: after 15 minutes the access cookie expires and the user signs in again, because refresh is not built (planned with 4.2 or 4.6).
- Accepted cost: the lifetimes are duplicated; a change to `JWT_*_EXPIRES_IN` needs a change in `client/lib/session.ts`.
- Accepted cost: signing out while the API is down clears the cookies but leaves the API's refresh hash valid until it expires.
- Accepted cost: Server Actions and components cannot be tested here; they are verified by running the stack.
- Follow-ups: token refresh; show the role once the API returns it.

## Revisit when
The client gets a component test runner, real users, or a deployment (then `Secure` and the lifetimes need a second look).
