#!/usr/bin/env bash
# The one command: ./deploy.sh [tag]
# backup -> build -> migrate -> createcachetable -> sync_beat_schedules -> seed -> bootstrap admin
# -> up -> wait for /readyz.  Rollback = ./deploy.sh <previous-tag> (it does NOT undo migrations:
# write migrations that the previous release can still run against).
set -euo pipefail
cd "$(dirname "$0")"

COMPOSE=(docker compose -f docker-compose.prod.yml)
TAG="${1:-$(git rev-parse --short HEAD 2>/dev/null || date +%Y%m%d%H%M)}"
export TAG

die() { echo "ERROR: $*" >&2; exit 1; }

# Read KEY from .env without sourcing it (values may contain characters bash would interpret).
env_value() {
  local line
  line="$(grep -E "^$1=" .env | tail -n1 || true)"
  line="${line#*=}"
  line="${line%%[[:space:]]#*}"              # strip an inline comment
  echo "${line%"${line##*[![:space:]]}"}"    # trim trailing spaces
}

echo "==> Preflight"
[[ -f .env ]] || die "No .env: copy .env.prod.example to .env and fill it in."
command -v docker >/dev/null || die "docker is not installed."
if [[ "$(stat -c '%a' .env 2>/dev/null || echo 600)" =~ [0-7][0-7][1-7] ]]; then
  echo "WARNING: .env is readable by other users; run: chmod 600 .env"
fi
for key in DJANGO_SECRET_KEY DB_PASSWORD ENCRYPTION_KEYS HMAC_KEY JWT_SIGNING_KEY \
           BACKUP_ENCRYPTION_PASSPHRASE ALLOWED_HOSTS CORS_ALLOWED_ORIGINS PUBLIC_URL; do
  [[ -n "$(env_value "$key")" ]] || die "$key is empty in .env"
done
[[ "$(env_value ENVIRONMENT)" == "prod" ]] || die "ENVIRONMENT must be prod in .env"
[[ "$(env_value PUBLIC_URL)" == https://* ]] || die "PUBLIC_URL must be https://..."
tpc="$(env_value TRUSTED_PROXY_COUNT)"
[[ "${tpc:-0}" =~ ^[0-9]+$ && "${tpc:-0}" -ge 1 ]] || die "TRUSTED_PROXY_COUNT must be at least 1 (nginx is in front)"
certs="$(env_value CERTS_DIR)"; certs="${certs:-./certs}"
[[ -f "$certs/fullchain.pem" && -f "$certs/privkey.pem" ]] \
  || die "TLS files missing: $certs/fullchain.pem and $certs/privkey.pem (certificate for hrms.vdtc.co.in)"
backup_host="$(env_value BACKUP_HOST_DIR)"; backup_host="${backup_host:-./backups}"
mkdir -p "$backup_host"
# The compose file publishes only 80 and 443. Refuse to go on if someone added port 8000.
if grep -Eq '^\s*-\s*"?(0\.0\.0\.0:)?8000:8000' docker-compose.prod.yml; then
  die "docker-compose.prod.yml publishes port 8000; it must stay unexposed"
fi
"${COMPOSE[@]}" config -q || die "docker-compose.prod.yml does not validate"

echo "==> Backing up database (skipped on a first deploy)"
if [[ -n "$("${COMPOSE[@]}" ps -q --status running db 2>/dev/null)" ]] \
   && [[ -n "$("${COMPOSE[@]}" ps -q --status running worker 2>/dev/null)" ]]; then
  ./scripts/backup.sh || die "pre-deploy backup failed; not deploying"
else
  echo "    no running database/worker yet: nothing to back up"
fi

echo "==> Building images ($TAG)"
"${COMPOSE[@]}" build

echo "==> Starting database and broker"
"${COMPOSE[@]}" up -d --wait db redis

echo "==> Migrating"
"${COMPOSE[@]}" run --rm migrate

run_manage() { "${COMPOSE[@]}" run --rm --no-deps -T api python manage.py "$@"; }

echo "==> Cache table, beat schedules, seed data (all idempotent)"
run_manage createcachetable
available="$(run_manage help --commands)"
has_cmd() { grep -qx "$1" <<<"$available"; }
for cmd in sync_beat_schedules seed_companies bootstrap_technical_admin; do
  has_cmd "$cmd" || die "management command $cmd is missing in this build"
done
run_manage sync_beat_schedules
run_manage seed_companies
for cmd in seed_employment_types seed_email_templates seed_offer_templates; do
  if has_cmd "$cmd"; then run_manage "$cmd"; else echo "    (warning) $cmd not available in this build"; fi
done
echo "==> Bootstrapping technical admin (idempotent)"
run_manage bootstrap_technical_admin

echo "==> Starting"
"${COMPOSE[@]}" up -d --remove-orphans

echo "==> Waiting for readiness"
host="$(env_value ALLOWED_HOSTS)"; host="${host%%,*}"
for _ in $(seq 1 60); do
  if "${COMPOSE[@]}" exec -T api curl -fsS -H "Host: $host" http://127.0.0.1:8000/readyz >/dev/null 2>&1; then
    echo "Deployed $TAG  ->  $(env_value PUBLIC_URL)"
    if [[ -n "$(env_value TECHNICAL_ADMIN_INITIAL_PASSWORD)" ]]; then
      echo "REMINDER: blank TECHNICAL_ADMIN_INITIAL_PASSWORD in .env now (the account must change it at first login)."
    fi
    exit 0
  fi
  sleep 2
done
echo "Not ready after 120s. Check: ${COMPOSE[*]} logs api worker" >&2
exit 1
