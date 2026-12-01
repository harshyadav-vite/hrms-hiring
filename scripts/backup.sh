#!/usr/bin/env bash
# Take an encrypted database backup now (same code path as the nightly Celery job, B03).
# Runs inside the worker container; the file lands in BACKUP_HOST_DIR on the host.
set -euo pipefail
cd "$(dirname "$0")/.."
docker compose -f docker-compose.prod.yml exec -T worker python manage.py backup_now
