# client

The web client of the RAG sandbox, a local RAG over the NestJS docs: Next.js (App Router), React, TypeScript and Tailwind CSS.

**Today** it is still the `create-next-app` scaffold.
**Planned:** sign-in, a chat page with streamed answers and their sources, stored conversation history and, after search works, an admin upload page.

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
pnpm build
pnpm exec tsc --noEmit   # after a build, which generates the types it reads
```
CI runs the same three on every pull request. There are no tests yet.

## Calling the API
The [API](../api/README.md) runs on `localhost:3001` under `/api/v1`; its contract is [`api/openapi.json`](../api/openapi.json). The client does not call it yet. The API's `CORS_ORIGINS` already allows `http://localhost:3000`.

## Before writing code
This Next.js version has breaking changes. Read the relevant guide in `node_modules/next/dist/docs/` first (see [AGENTS.md](AGENTS.md)).

## Where to read next
- [Runbook](../docs/RUNBOOK.md) and [architecture](../docs/ARCHITECTURE.md).
- [What the product is and its priorities](../docs/BUSINESS_MODEL.md).
- [CLAUDE.md](../CLAUDE.md): the rules for contributors and agents.
