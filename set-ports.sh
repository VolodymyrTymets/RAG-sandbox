#!/bin/sh
# Derives a non-colliding set of HOST-side ports from one base port, so two checkouts can run at once.
# Writes ./.env (read by docker compose for the ${EXPOSE_*} ports), api/.env (a local, non-docker API run), client/.env (API_URL
# for a local, non-docker client run) and, when it exists, CORS_ORIGINS in api/.env.development. Container-internal ports
# (3000, 3001, 5432, 6379, 9092) never change, so client/.env.development (API_URL=http://api:3001) is never touched.
# Usage: ./set-ports.sh <BASE_PORT>     (3000 gives client 3000, API 3001, Postgres 3002, Redis 3003, Kafka 3004,
# Langfuse 3005, Neo4j 3006)
set -eu

# Work relative to this script (the repo root), not the caller's directory: from a
# subdirectory this would otherwise write a stray .env there and still report success.
cd "$(dirname "$0")"

usage() {
  echo "Usage: ./set-ports.sh <BASE_PORT>" >&2
  echo "BASE_PORT must be a whole number, 1024-65529." >&2
  echo "Derives CLIENT_PORT (=BASE), API_PORT (=BASE+1), POSTGRES_PORT (=BASE+2)," >&2
  echo "REDIS_PORT (=BASE+3), KAFKA_PORT (=BASE+4) and LANGFUSE_PORT (=BASE+5) and NEO4J_PORT (=BASE+6): the host-side ports of this stack." >&2
  exit 1
}

case "${1:-}" in
  '' | *[!0-9]*) usage ;;
esac
BASE_PORT=$1
if [ "$BASE_PORT" -lt 1024 ] || [ "$BASE_PORT" -gt 65529 ]; then
  usage
fi

CLIENT_PORT=$((BASE_PORT))
API_PORT=$((BASE_PORT + 1))
POSTGRES_PORT=$((BASE_PORT + 2))
REDIS_PORT=$((BASE_PORT + 3))
KAFKA_PORT=$((BASE_PORT + 4))
LANGFUSE_PORT=$((BASE_PORT + 5))
NEO4J_PORT=$((BASE_PORT + 6))
CLIENT_ORIGIN="http://localhost:$CLIENT_PORT"

# Sets KEY=VALUE in FILE: replaces an existing KEY= line, appends otherwise. One awk pass,
# so a file whose last line has no trailing newline does not get the key glued onto it.
set_kv() {
  file="$1"
  key="$2"
  value="$3"
  touch "$file"
  # Written back into the same file, not moved over it: the file keeps its permissions (and a symlink stays one). The temp
  # copy can hold secrets, so only the owner may read it.
  (umask 077 && awk -v k="$key" -v v="$value" '
    BEGIN { FS = OFS = "=" }
    $1 == k { $0 = k "=" v; found = 1 }
    { print }
    END { if (!found) print k "=" v }
  ' "$file" > "$file.tmp") && cat "$file.tmp" > "$file" && rm -f "$file.tmp"
}

# Rewrites only the :<port>/ part of an existing KEY=scheme://...@host:port/... line.
# Does nothing when the file or the key is missing: it overrides a value, never invents one.
set_url_port() {
  file="$1"
  key="$2"
  port="$3"
  [ -f "$file" ] || return 0
  grep -q "^${key}=.*://" "$file" 2>/dev/null || return 0
  if ! grep -qE "^${key}=.*://[^/]*:[0-9]+/" "$file"; then
    echo "warning: $key in $file has no :port/ to rewrite; a local run still uses its old port" >&2
    return 0
  fi
  sed -E -i.bak "s|(^${key}=.*://[^/]*:)[0-9]+(/.*)|\\1${port}\\2|" "$file"
  rm -f "$file.bak"
}

echo "Deriving ports from base $BASE_PORT:"
echo "  CLIENT_PORT=$CLIENT_PORT"
echo "  API_PORT=$API_PORT"
echo "  POSTGRES_PORT=$POSTGRES_PORT"
echo "  REDIS_PORT=$REDIS_PORT"
echo "  KAFKA_PORT=$KAFKA_PORT"
echo "  LANGFUSE_PORT=$LANGFUSE_PORT"
echo "  NEO4J_PORT=$NEO4J_PORT"

echo "Writing $PWD/.env (docker compose host ports)..."
# EXPOSE_* (compose's published host ports) are named apart from PORT and REDIS_PORT (the
# API process's own settings): a shell that exports REDIS_PORT cannot then override compose.
set_kv "$PWD/.env" EXPOSE_CLIENT_PORT "$CLIENT_PORT"
set_kv "$PWD/.env" EXPOSE_API_PORT "$API_PORT"
set_kv "$PWD/.env" EXPOSE_POSTGRES_PORT "$POSTGRES_PORT"
set_kv "$PWD/.env" EXPOSE_REDIS_PORT "$REDIS_PORT"
set_kv "$PWD/.env" EXPOSE_KAFKA_PORT "$KAFKA_PORT"
set_kv "$PWD/.env" EXPOSE_LANGFUSE_PORT "$LANGFUSE_PORT"
set_kv "$PWD/.env" EXPOSE_NEO4J_PORT "$NEO4J_PORT"

echo "Writing $PWD/api/.env (local, non-docker API run)..."
# A local run dials Postgres, Redis and Kafka on their published host ports, which just changed;
# without this a second checkout would keep using the first one's database and queue.
set_kv "$PWD/api/.env" PORT "$API_PORT"
set_kv "$PWD/api/.env" REDIS_PORT "$REDIS_PORT"
set_kv "$PWD/api/.env" CORS_ORIGINS "$CLIENT_ORIGIN"
set_kv "$PWD/api/.env" KAFKA_BOOTSTRAP_SERVERS "localhost:$KAFKA_PORT"
set_kv "$PWD/api/.env" NEO4J_URI "bolt://localhost:$NEO4J_PORT"
set_url_port "$PWD/api/.env" DATABASE_URL "$POSTGRES_PORT"

# A client run on the host calls the API on its published host port, which just changed (ADR-116). Skipped when there is no
# client/ directory, so the script still works in a checkout without one.
if [ -d "$PWD/client" ]; then
  echo "Writing $PWD/client/.env (local, non-docker client run)..."
  set_kv "$PWD/client/.env" API_URL "http://localhost:$API_PORT"
fi

# The containers' file holds secrets, so it is never created here: only its CORS line follows the client port.
if [ -f "$PWD/api/.env.development" ]; then
  echo "Writing CORS_ORIGINS in $PWD/api/.env.development..."
  set_kv "$PWD/api/.env.development" CORS_ORIGINS "$CLIENT_ORIGIN"
fi

echo "Done."
