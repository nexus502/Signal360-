#!/bin/sh
set -e

DB_FILE="${SIGNAL360_DB_PATH:-/data/signal360.sqlite3}"

# First-run: initialise and seed the database
if [ ! -f "$DB_FILE" ]; then
    echo "[entrypoint] Database not found at $DB_FILE — initialising..."
    python3 server.py init-db
    python3 server.py seed
    echo "[entrypoint] Database ready."
else
    echo "[entrypoint] Existing database found at $DB_FILE — skipping seed."
fi

REFRESH="${SIGNAL360_REFRESH_INTERVAL_SECONDS:-900}"
PORT="${PORT:-8080}"

echo "[entrypoint] Starting Signal360 on port $PORT (refresh every ${REFRESH}s)"
exec python3 server.py serve --host 0.0.0.0 --port "$PORT" --refresh "$REFRESH"
