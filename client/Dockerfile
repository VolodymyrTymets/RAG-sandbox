# Development image for the web client (ADR-106): it runs the Next.js dev server only. The production image is `Dockerfile.production` (RAG-8.1, ADR-155).
# docker-compose.yml mounts the source over /app and keeps node_modules and .next in volumes.

FROM node:24-slim

# The pnpm named by package.json's packageManager.
COPY --from=ghcr.io/pnpm/pnpm:12.4.2 /opt/pnpm /opt/pnpm
RUN ln -s /opt/pnpm/pnpm /usr/local/bin/pnpm \
    && mkdir -p /app/.next \
    && chown -R node:node /app

# Next.js sends usage data to its vendor unless told not to; everything here stays local (rule P1).
ENV NEXT_TELEMETRY_DISABLED=1

USER node
WORKDIR /app

# Dependencies first, so a source change does not reinstall them.
COPY --chown=node:node package.json pnpm-lock.yaml pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile

COPY --chown=node:node . .

CMD ["pnpm", "dev"]
