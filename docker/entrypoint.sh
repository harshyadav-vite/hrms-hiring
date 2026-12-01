#!/usr/bin/env bash
# Waits for PostgreSQL, then execs the command. It never runs migrations (deploy.sh runs the
# one-shot `migrate` service, so replicas and restarts cannot migrate concurrently).
set -euo pipefail
python - <<'PY'
import os
import sys
import time

import psycopg

params = dict(
    host=os.environ.get("DB_HOST", "db"),
    port=os.environ.get("DB_PORT", "5432"),
    user=os.environ.get("DB_USER", "postgres"),
    password=os.environ["DB_PASSWORD"],
    dbname=os.environ.get("DB_NAME", "hrms"),
    connect_timeout=3,
)
for _ in range(60):
    try:
        psycopg.connect(**params).close()
        sys.exit(0)
    except Exception:
        time.sleep(1)
sys.exit("database not reachable")
PY
exec "$@"
