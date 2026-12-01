#!/usr/bin/env bash
# Usage: scripts/restore.sh <backup file name in /backups> <target database> [--i-know --replace]
# Restores into a SCRATCH database by default (restore drill). Restoring over the live database
# needs --i-know and --replace and must be done with api, worker and beat stopped:
#   docker compose -f docker-compose.prod.yml stop api worker beat
set -euo pipefail
cd "$(dirname "$0")/.."
FILE="${1:?backup file name (see: ls \$BACKUP_HOST_DIR)}"
TARGET="${2:?target database name, e.g. hrms_restore_check}"
shift 2
docker compose -f docker-compose.prod.yml run --rm --no-deps -T worker \
  python manage.py restore_backup "/backups/$(basename "$FILE")" --target-db "$TARGET" "$@"
