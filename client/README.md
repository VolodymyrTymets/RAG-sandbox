# client

The web client of the RAG sandbox, a local RAG over the NestJS docs: Next.js (App Router), React, TypeScript and Tailwind CSS.

**Today** it has sign-in and the chat page: streamed answers with their sources and the stored chats (RAG-4.1, RAG-4.6).
**Planned:** after search works, an admin upload page.

## Run it
With the whole stack: `docker compose up -d --build` from the repo root (see the [runbook](../docs/RUNBOOK.md)).

On its own it needs Node 24 and pnpm 12.4.2 (pinned in `package.json`). Use pnpm only. Run these from `client/`:
```bash
pnpm install --frozen-lockfile
pnpm dev          # http://localhost:3000
```

## Check it
```bash
pnpm lint
pnpm test         # the logic in lib/, with node:test
pnpm build
pnpm exec tsc --noEmit   # after a build, which generates the types it reads
```

## Calling the API
The browser never calls the [API](../api/README.md). The Next.js server does, at `API_URL`, with the tokens from two httpOnly cookies ([ADR-116](../docs/decisions/ADR-116-client-session-cookies.md), [ADR-125](../docs/decisions/ADR-125-chat-page-stream-and-markdown.md), [ADR-126](../docs/decisions/ADR-126-client-token-refresh.md)). The contract is [`api/openapi.json`](../api/openapi.json).

## Before writing code
This Next.js version has breaking changes. Read the relevant guide in `node_modules/next/dist/docs/` first (see [AGENTS.md](AGENTS.md)).

## Where to read next
- [Runbook](../docs/RUNBOOK.md) and [architecture](../docs/ARCHITECTURE.md).
- [What the product is and its priorities](../docs/BUSINESS_MODEL.md).
- [CLAUDE.md](../CLAUDE.md): the rules for contributors and agents.
