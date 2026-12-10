# ADR-126 — Renew the web session in `proxy.ts`, one refresh per token

- **Date:** 2026-12-10
- **Status:** accepted; amends ADR-116 (which had no refresh)
- **Deciders:** maintainer
- **Ticket:** RAG-4.6

## Context
The access token lives 15 minutes, so the chat signed its user out four times an hour. `POST /auth/refresh` rotates the
refresh token: a token works once, and a second request with it is a 401. A page load, a prefetch and a question can all
arrive with the same expired session.

## Decision
- **`client/proxy.ts` renews the session,** and nothing else does: it runs before `/`, `/sign-in` and `/api/chat/*`, when
  the access cookie is gone and the refresh cookie is there. It sets the new cookies on the response and on the request it
  passes on. A sign-in being submitted is left alone.
- **The access cookie lives 14 minutes,** a minute less than its token, so renewal happens before the API refuses it.
- **Calls with one refresh token share one request,** and a success is reused for 10 seconds, for requests that left the
  browser before it had the new cookies (`client/lib/refresh.ts`).
- **Three outcomes:** renewed; refused (401), which deletes both cookies; unavailable (anything else), which keeps them, so
  an API that is down does not sign anyone out. The call is given up after 10 seconds and counts as unavailable.

The shared refresh is module-level state, an exception to `ts-core.md` rule 8 approved with the plan. The Next.js 16 guide
says of the proxy: "you should not attempt relying on shared modules or globals". It was therefore checked before anything
was built on it: ten parallel requests with one token, under `next dev` in the client container, made one refresh call and
all ten got the same new pair. Nothing else has been checked.

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| Redirect to sign-in when the token expires | the maintainer asked for renewal in this ticket |
| Refresh in a Route Handler, the proxy only redirecting there | a second hop on every renewal, and the stream route would need its own path |
| Refresh in each page, action and route | a render cannot set cookies, and three places to get the race wrong |
| A longer access token | weakens the API's setting to cover for the client |

## Consequences
- Positive: no page, action or route knows about renewal.
- Accepted cost: within the 10 seconds, whoever holds the old refresh token and reaches the web server gets the new pair.
- Accepted cost: the guarantee holds for one server process.
- Accepted cost: if the API rotates the token and its answer takes more than 10 seconds, the new pair is lost and the next
  request signs the user out.
- Follow-ups: none planned.

## Revisit when
The client runs as `next start`, as more than one process or container, or the proxy is deployed apart from the server;
or a Next.js upgrade changes how the proxy is run.
