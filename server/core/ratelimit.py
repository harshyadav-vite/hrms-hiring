"""Rate limiting in PostgreSQL (CONTRACTS section 4.13, A03: Redis may be flushed at any time).

Fixed windows: ``hit`` does one atomic ``INSERT ... ON CONFLICT DO UPDATE`` on
``core_ratecounter(bucket)`` so concurrent requests cannot lose counts. Old rows are purged by the
hourly ``core.purge_ratecounters`` task.
"""

from __future__ import annotations

import datetime as dt
import time
from dataclasses import dataclass

from django.conf import settings
from django.db import connections
from rest_framework.throttling import BaseThrottle

from core.clientip import client_ip
from core.errors import RateLimited

__all__ = ["RateResult", "check_or_raise", "client_ip", "hit", "throttle"]


@dataclass
class RateResult:
    allowed: bool
    count: int
    retry_after: int


_UPSERT = """
INSERT INTO core_ratecounter (bucket, count, expires_at)
VALUES (%s, 1, %s)
ON CONFLICT (bucket) DO UPDATE SET count = core_ratecounter.count + 1
RETURNING count
"""


def hit(key: str, *, limit: int, window_seconds: int, now: float | None = None) -> RateResult:
    """Count one hit for ``key`` in the current window; ``allowed`` is False once over ``limit``.

    Runs on ``settings.RATELIMIT_DB_ALIAS``, a separate autocommit connection to the same database:
    the increment commits at once, so (a) concurrent requests sharing a bucket (a campus NAT, a
    webhook burst) never queue behind another request's open transaction and (b) an attempt that was
    counted stays counted when its request rolls back (a 5xx, a failed write).
    """
    moment = time.time() if now is None else now
    window_start = int(moment // window_seconds) * window_seconds
    window_end = window_start + window_seconds
    bucket = f"{key}|{window_start}"[:250]
    expires_at = dt.datetime.fromtimestamp(window_end + 60, tz=dt.UTC)
    with connections[getattr(settings, "RATELIMIT_DB_ALIAS", "default")].cursor() as cursor:
        cursor.execute(_UPSERT, [bucket, expires_at])
        count = cursor.fetchone()[0]
    retry_after = max(1, int(window_end - moment) + 1)
    return RateResult(allowed=count <= limit, count=count, retry_after=retry_after)


def check_or_raise(
    key: str, *, limit: int, window_seconds: int, code: str = "RATE_LIMITED"
) -> None:
    result = hit(key, limit=limit, window_seconds=window_seconds)
    if not result.allowed:
        raise RateLimited(
            f"Too many attempts. Please wait {result.retry_after} seconds and try again.",
            code=code,
            retry_after=result.retry_after,
        )


_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def parse_rate(rate: str) -> tuple[int, int]:
    """``"60/m"`` -> (60, 60)."""
    number, _, unit = rate.partition("/")
    return int(number), _UNITS[unit.strip().lower()[:1] or "m"]


def throttle(scope: str, rate: str) -> type[BaseThrottle]:
    """DRF throttle class factory: ``throttle_classes = [throttle("export", "20/m")]``.

    The key is the scope plus the user id (or the client IP when anonymous).
    """
    limit, window = parse_rate(rate)

    class PostgresThrottle(BaseThrottle):
        def allow_request(self, request, view) -> bool:
            user = getattr(request, "user", None)
            who = str(user.pk) if getattr(user, "pk", None) else (client_ip(request) or "unknown")
            result = hit(f"throttle:{scope}:{who}", limit=limit, window_seconds=window)
            self._retry = result.retry_after
            if not result.allowed:
                raise RateLimited(
                    f"Too many attempts. Please wait {result.retry_after} seconds and try again.",
                    retry_after=result.retry_after,
                )
            return True

        def wait(self):
            return getattr(self, "_retry", None)

    PostgresThrottle.__name__ = f"PostgresThrottle[{scope}]"
    return PostgresThrottle
