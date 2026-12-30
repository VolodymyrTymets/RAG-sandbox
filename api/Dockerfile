# Container image for the API, the worker and the consumers (task 11.1, ADR-0030; `production` since RAG-8.1). Build a target:
#   docker build --target development -t poc-api .
#   docker build --target worker -t poc-worker .
#   docker build --platform linux/arm64 --target production -t rag-api:prod .
# All wait for Postgres, then run their command: `development` and `production` serve, `worker` runs the arq worker. None migrates;
# that is a one-off run of the same image (ADR-147):
#   docker run ... poc-api sh -c "alembic upgrade head && python -m app.cli --setup-checkpointer && python -m app.cli --setup-memory-store && python -m app.seeds"

FROM python:3.14-slim AS base

# Pinned to the uv the lockfile was made with; `uv sync --locked` fails if uv.lock is stale.
COPY --from=ghcr.io/astral-sh/uv:0.12.22 /uv /uvx /bin/

ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_NO_CACHE=1 \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    PATH=/app/.venv/bin:$PATH \
    HOST=0.0.0.0

# A non-root user owns the app and the virtualenv.
RUN useradd --system --create-home --shell /usr/sbin/nologin app \
    && mkdir /app \
    && chown app:app /app
USER app
WORKDIR /app

# Dependencies first, so a source change does not reinstall them.
COPY --chown=app:app pyproject.toml uv.lock .python-version README.md ./
RUN uv sync --locked --no-dev --no-install-project

COPY --chown=app:app app ./app
COPY --chown=app:app migrations ./migrations
COPY --chown=app:app alembic.ini ./
COPY --chown=app:app scripts ./scripts
COPY --chown=app:app docker-entrypoint.sh ./
RUN uv sync --locked --no-dev

ENTRYPOINT ["./docker-entrypoint.sh"]


FROM base AS development
# Adds the dev group and the tests, so the suite can run inside the container.
RUN uv sync --locked
COPY --chown=app:app tests ./tests
COPY --chown=app:app openapi.json ./
CMD ["api"]


FROM base AS worker
CMD ["arq", "app.worker.WorkerSettings"]


FROM base AS production
# What a deployment would run (RAG-8.1, ADR-155): `base` has no dev group and no tests, and APP_ENV=production keeps the sample users out
# (the seeds registry) and makes the app refuse weak JWT secrets. Set DATABASE_URL and the two JWT secrets, plus the rest of
# the settings, at `docker run`. The same image runs the worker and the consumers with another command. Build for the Fargate
# CPU: docker build --platform linux/arm64 --target production -t rag-api:prod .
ENV APP_ENV=production
CMD ["api"]
