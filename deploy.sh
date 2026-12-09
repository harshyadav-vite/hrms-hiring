#!/usr/bin/env bash
# The one command: ./deploy.sh [tag]
#
#   preflight -> build -> start db+redis -> backup -> migrate -> createcachetable
#   -> sync_beat_schedules -> seed -> bootstrap admin -> up -> wait for /readyz
#
# Which code is deployed (the tag):
#   * no argument      builds the CURRENT checkout and tags the images with its short commit id;
#   * <tag> with images `hrms-server:<tag>` and `hrms-client:<tag>` already on this host
#                      deploys those images as they are, no build (this is how you ROLL BACK:
#                      `./deploy.sh <previous-sha>`; the images of earlier releases are kept);
#   * <tag> without images, and <tag> is a git ref (commit, tag, branch)
#                      only builds when the checkout is AT that ref, otherwise it refuses and
#                      tells you to `git checkout <tag>` first, so a tag never names other code;
#   * <tag> that is not a git ref   a new label for a build of the current checkout.
# A rollback does NOT undo migrations: write migrations the previous release can still run against.
#
# Backup: whenever the database already holds data, a backup is taken BEFORE the migration with
# the new image (`manage.py backup_now`, the same code as the nightly job). If it fails, nothing
# is migrated and the script stops. Only a true first deploy (no data yet) skips it.
set -euo pipefail
cd "$(dirname "$0")"

COMPOSE=(docker compose -f docker-compose.prod.yml)
die() { echo "ERROR: $*" >&2; exit 1; }

# Read KEY from .env without sourcing it (values may contain characters bash would interpret).
env_value() {
  local line
  line="$(grep -E "^$1=" .env | tail -n1 || true)"
  line="${line#*=}"
  line="${line%%[[:space:]]#*}"              # strip an inline comment
  line="${line%"${line##*[![:space:]]}"}"    # trim trailing spaces
  if [[ "$line" =~ ^\'(.*)\'$ || "$line" =~ ^\"(.*)\"$ ]]; then line="${BASH_REMATCH[1]}"; fi
  echo "$line"
}

image_exists() { docker image inspect "$1" >/dev/null 2>&1; }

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
# nginx in the web image runs as uid/gid 101 (not root): it must be able to read the private key.
# certbot writes privkey.pem as root 0600, which would stop nginx at the next start or reload.
NGINX_UID=101
nginx_can_read() {   # nginx_can_read FILE -> 0 if uid/gid 101 can read it (owner, group or other bit)
  local mode owner group
  read -r mode owner group < <(stat -c '%a %u %g' "$1") || return 1
  mode="$(printf '%03d' "$mode")"
  (( ${mode:2:1} & 4 )) && return 0
  [[ "$group" == "$NGINX_UID" ]] && (( ${mode:1:1} & 4 )) && return 0
  [[ "$owner" == "$NGINX_UID" ]] && (( ${mode:0:1} & 4 )) && return 0
  return 1
}
if ! nginx_can_read "$certs/privkey.pem"; then
  if [[ "$(id -u)" == 0 ]]; then
    chgrp "$NGINX_UID" "$certs/privkey.pem" && chmod 640 "$certs/privkey.pem"       || die "could not make $certs/privkey.pem readable by nginx (group $NGINX_UID)"
    echo "    fixed: $certs/privkey.pem is now group $NGINX_UID, mode 640 (nginx runs as uid $NGINX_UID)"
  else
    die "nginx (uid $NGINX_UID) cannot read $certs/privkey.pem. As root run: chgrp $NGINX_UID $certs/privkey.pem && chmod 640 $certs/privkey.pem (or run this script as root). Renewals keep it that way only with scripts/certbot-deploy-hook.sh."
  fi
fi
nginx_can_read "$certs/fullchain.pem" || die "nginx (uid $NGINX_UID) cannot read $certs/fullchain.pem (make it mode 644)"
backup_host="$(env_value BACKUP_HOST_DIR)"; backup_host="${backup_host:-./backups}"
mkdir -p "$backup_host"
# The compose file publishes only 80 and 443. Refuse to go on if someone added port 8000.
if grep -Eq '^\s*-\s*"?(0\.0\.0\.0:)?8000:8000' docker-compose.prod.yml; then
  die "docker-compose.prod.yml publishes port 8000; it must stay unexposed"
fi

# --- which tag, and do we build? ---
head_sha="$(git rev-parse HEAD 2>/dev/null || true)"
if [[ $# -ge 1 ]]; then
  TAG="$1"
else
  TAG="$(git rev-parse --short HEAD 2>/dev/null || date +%Y%m%d%H%M)"
fi
[[ "$TAG" =~ ^[A-Za-z0-9_][A-Za-z0-9_.-]{0,100}$ ]] || die "tag '$TAG' is not a valid image tag"
export TAG

BUILD=1
if image_exists "hrms-server:$TAG" && image_exists "hrms-client:$TAG" && [[ $# -ge 1 ]]; then
  BUILD=0
  echo "    images hrms-server:$TAG and hrms-client:$TAG exist: deploying them without a build"
elif [[ $# -ge 1 ]]; then
  ref_sha="$(git rev-parse --verify -q "$TAG^{commit}" 2>/dev/null || true)"
  if [[ -n "$ref_sha" && "$ref_sha" != "$head_sha" ]]; then
    die "no images for '$TAG' on this host and the checkout is at $(git rev-parse --short HEAD), not $TAG. Run: git checkout $TAG && ./deploy.sh $TAG"
  fi
fi
if [[ $BUILD -eq 1 && -n "$(git status --porcelain 2>/dev/null)" ]]; then
  echo "WARNING: the checkout has uncommitted changes; the image tagged '$TAG' will contain them."
fi
"${COMPOSE[@]}" config -q || die "docker-compose.prod.yml does not validate"

if [[ $BUILD -eq 1 ]]; then
  echo "==> Building images ($TAG)"
  "${COMPOSE[@]}" build
fi

echo "==> Starting database and broker"
"${COMPOSE[@]}" up -d --wait db redis

# Is there data to protect? (the jobs table exists once the first migration has run)
db_has_data() {
  local out
  out="$("${COMPOSE[@]}" exec -T db sh -c \
    'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT to_regclass('"'"'public.core_jobrun'"'"') IS NOT NULL"' \
    2>/dev/null | tr -d '[:space:]')" || out=""
  [[ "$out" == "t" ]]
}

echo "==> Backing up the database before migrating"
if db_has_data; then
  "${COMPOSE[@]}" run --rm --no-deps worker python manage.py backup_now \
    || die "pre-migration backup failed; nothing was migrated. Fix the backup first (see the error above)."
else
  echo "    first deploy (no data yet): nothing to back up"
fi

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
