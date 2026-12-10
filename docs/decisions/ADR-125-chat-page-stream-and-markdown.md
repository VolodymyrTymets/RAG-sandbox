# ADR-125 — Pass the chat stream through the Next.js server and render answers with react-markdown

- **Date:** 2026-12-10
- **Status:** accepted
- **Deciders:** maintainer
- **Ticket:** RAG-4.6

## Context
The chat page needs the answer as it is generated. The browser has no token (ADR-116), so it cannot call `POST /chat/stream`
itself. qwen3:8b answers in Markdown, and the client had nothing that renders it.

## Decision
- **A Route Handler, `POST /api/chat/stream`,** reads the access cookie, calls the API and returns its event stream unchanged,
  with `cache-control: no-cache, no-transform` so nothing compresses or holds tokens back. It forwards the request's abort
  signal, so leaving the page stops the model.
- **It accepts only its own page:** the `Origin` host must equal `Host` (403). `SameSite=Lax` is not enough here, because
  another app on another port of `localhost` is the same site. `proxy.ts` makes the same check before it renews a session
  for `/api/*`, so such a page cannot spend the refresh token either. Of an API refusal only the status is passed on.
- **The browser reads the stream with `fetch`** and the parser in `client/lib/chat-stream.ts`; the state of an answer is a
  reducer in `client/lib/chat-state.ts`. Both are pure and tested with `node:test`.
- **A chat is a query parameter of `/`** (`?chat=<id>`). After the first answer of a new chat the address is changed with the
  native history API, so the page is not loaded again. Each server render has its own React key, and the view aborts a
  running answer when it is hidden or unmounted.
- **Answers are rendered with `react-markdown` 10.1.0** (a new dependency, approved with the plan). Model text is untrusted:
  raw HTML stays text, `javascript:` links lose their address, and images are not rendered, because loading one would send a
  request off the machine (P1).

## Rejected alternatives
| Alternative | Why not |
|-------------|---------|
| A Server Action that returns the stream | actions run one at a time per page and are made for mutations, not for a long response |
| A token in the browser, calling the API directly | undoes ADR-116 |
| A small Markdown parser of our own | the maintainer chose the library; a parser is not what this project practises |
| Plain text | code examples are unreadable |
| `/chat/[id]` as a route | a new chat would move to another route when its first answer ends, and remount |

## Consequences
- Positive: no token reaches browser JavaScript, and the API is unchanged.
- Accepted cost: 79 packages came with `react-markdown`. No new service or model; memory (P4) is unchanged apart from them.
- Accepted cost: the Route Handler and the components have no automated tests (the client has no runner for them).
- Follow-ups: Markdown tables and syntax highlighting, renaming and deleting chats, a stop button (none is in the scope breakdown).

## Revisit when
The chat needs a second stream or a two-way connection, or answers need Markdown that `react-markdown` does not cover alone.
