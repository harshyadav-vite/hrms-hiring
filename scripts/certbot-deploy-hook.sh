#!/usr/bin/env bash
# certbot deploy hook: copy the renewed certificate where the web container reads it, readable by
# nginx (uid/gid 101, not root), then reload nginx. certbot runs this only after a successful
# renewal and sets RENEWED_LINEAGE (for example /etc/letsencrypt/live/hrms.vdtc.co.in).
#
#   certbot renew --deploy-hook /opt/hrms/scripts/certbot-deploy-hook.sh
#
# Needs HRMS_DIR (the checkout holding docker-compose.prod.yml and .env) and, unless it is
# ./certs, CERTS_DIR (the same folder as CERTS_DIR in .env). Run as root (certbot does).
set -euo pipefail
: "${RENEWED_LINEAGE:?certbot sets RENEWED_LINEAGE; run this through certbot --deploy-hook}"
HRMS_DIR="${HRMS_DIR:-$(cd "$(dirname "$0")/.." && pwd)}"
CERTS_DIR="${CERTS_DIR:-$HRMS_DIR/certs}"
NGINX_GID=101

install -d -m 0755 "$CERTS_DIR"
install -m 0644 -o root -g root "$RENEWED_LINEAGE/fullchain.pem" "$CERTS_DIR/fullchain.pem"
install -m 0640 -o root -g "$NGINX_GID" "$RENEWED_LINEAGE/privkey.pem" "$CERTS_DIR/privkey.pem"
cd "$HRMS_DIR"
docker compose -f docker-compose.prod.yml exec -T web nginx -s reload
echo "certbot-deploy-hook: certificate installed in $CERTS_DIR and nginx reloaded"
