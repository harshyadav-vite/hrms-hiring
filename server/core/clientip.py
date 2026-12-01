"""Client IP resolution behind trusted proxies (re-exported by ``core.ratelimit``)."""

from __future__ import annotations

import ipaddress

from django.conf import settings


def _valid(value: str) -> str | None:
    try:
        return str(ipaddress.ip_address(value.strip()))
    except ValueError:
        return None


def client_ip(request) -> str | None:
    """The real client address.

    ``TRUSTED_PROXY_COUNT`` = number of proxies we run in front of the app (nginx = 1). Each proxy
    appends its peer to ``X-Forwarded-For``, so the client is the Nth entry from the right; entries
    further left are client-supplied and ignored. With 0 trusted proxies the header is ignored.
    """
    remote = _valid(request.META.get("REMOTE_ADDR", "") or "")
    trusted = int(getattr(settings, "TRUSTED_PROXY_COUNT", 0) or 0)
    if trusted <= 0:
        return remote
    header = request.META.get("HTTP_X_FORWARDED_FOR", "")
    chain = [part for part in (p.strip() for p in header.split(",")) if part]
    if len(chain) < trusted:
        return remote
    return _valid(chain[-trusted]) or remote
