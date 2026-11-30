"""Health endpoints (CONTRACTS section 4.22). Plain Django views: no auth, no idempotency."""

from __future__ import annotations

import os

import structlog
from django.conf import settings
from django.db import connection
from django.http import JsonResponse
from django.views.decorators.http import require_GET

log = structlog.get_logger("hrms.health")


def check_database() -> bool:
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        return True
    except Exception:  # noqa: BLE001
        log.warning("health.database_failed")
        return False


def check_redis() -> bool:
    try:
        import redis

        client = redis.Redis.from_url(
            settings.CELERY_BROKER_URL, socket_connect_timeout=1, socket_timeout=1
        )
        return bool(client.ping())
    except Exception:  # noqa: BLE001
        log.warning("health.redis_failed")
        return False


def check_celery_broker() -> bool:
    try:
        from config.celery import app

        with app.connection_for_write() as conn:
            conn.ensure_connection(max_retries=0, timeout=1)
        return True
    except Exception:  # noqa: BLE001
        log.warning("health.broker_failed")
        return False


def check_libreoffice() -> bool:
    path = settings.SOFFICE_PATH
    return bool(path) and os.path.isfile(path) and os.access(path, os.X_OK)


@require_GET
def healthz(request):
    return JsonResponse({"status": "ok"})


@require_GET
def readyz(request):
    checks = {
        "database": check_database(),
        "redis": check_redis(),
        "celery_broker": check_celery_broker(),
        "libreoffice": check_libreoffice(),
    }
    ok = all(checks.values())
    return JsonResponse(
        {
            "status": "ok" if ok else "unavailable",
            "checks": {k: "ok" if v else "fail" for k, v in checks.items()},
        },
        status=200 if ok else 503,
    )
