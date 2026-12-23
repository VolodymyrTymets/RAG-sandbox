#!/bin/sh
# Container entrypoint (task 11.1, ADR-147): wait for Postgres, then run the command. It neither migrates nor seeds: that is
# a one-off step, the same image with another command (the `migrate` service of docker-compose.yml).
# `set -e` makes a failing wait stop the container with its status (rule D5); `exec` makes the command PID 1, so
# `docker stop` delivers SIGTERM to it and the graceful shutdown runs.
set -eu

: "${DATABASE_URL:?DATABASE_URL is not set}"

python scripts/wait_for_postgres.py

exec "$@"
