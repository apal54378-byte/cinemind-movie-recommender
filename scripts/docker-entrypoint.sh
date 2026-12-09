#!/bin/sh
# Wait briefly for PostgreSQL, create missing tables, then serve the app.
set -e

if [ -n "${DATABASE_URL}" ]; then
  attempt=1
  max_attempts="${DB_STARTUP_ATTEMPTS:-15}"
  until python -m backend.init_db; do
    if [ "${attempt}" -ge "${max_attempts}" ]; then
      echo "Database initialization failed after ${attempt} attempts." >&2
      exit 1
    fi
    echo "Database not ready yet (attempt ${attempt}/${max_attempts}); retrying in 2s..." >&2
    attempt=$((attempt + 1))
    sleep 2
  done
fi

exec uvicorn backend.app:app \
  --host 0.0.0.0 \
  --port "${PORT:-8000}" \
  --proxy-headers \
  --forwarded-allow-ips "${FORWARDED_ALLOW_IPS:-*}"
