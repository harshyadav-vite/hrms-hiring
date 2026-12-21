"""Middleware (CONTRACTS section 4.21): request id, access log. Later checkpoints add the rest."""

from __future__ import annotations

import hmac
import re
import time
import uuid
from urllib.parse import urlsplit

import structlog
from corsheaders.conf import conf as cors_conf
from corsheaders.middleware import (
    ACCESS_CONTROL_ALLOW_CREDENTIALS,
    ACCESS_CONTROL_ALLOW_HEADERS,
    ACCESS_CONTROL_ALLOW_METHODS,
    ACCESS_CONTROL_ALLOW_ORIGIN,
    ACCESS_CONTROL_EXPOSE_HEADERS,
    ACCESS_CONTROL_MAX_AGE,
    CorsMiddleware,
)
from django.conf import settings
from django.core.cache import cache
from django.utils.cache import patch_vary_headers

from core.clientip import client_ip
from core.logging import sanitize_path

_REQUEST_ID_OK = re.compile(r"^[A-Za-z0-9_\-]{8,64}$")
log = structlog.get_logger("hrms.access")

SKIP_ACCESS_LOG = ("/healthz", "/readyz")
PUBLIC_PREFIX = "/api/v1/public/"
API_PREFIX = "/api/"
# These two rely on the httpOnly SameSite=Strict refresh cookie rather than a bearer token, so a
# forged cross-site request would carry the cookie. Origin must be the app's own (U04 mounts them).
COOKIE_AUTH_PATHS = frozenset({"/api/v1/auth/refresh", "/api/v1/auth/logout"})
WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
PUBLIC_ORIGINS_CACHE_KEY = "cors:public_origins"
PUBLIC_ORIGINS_TTL = 30  # seconds: an edited allow-list applies within half a minute


def origin_of(url: str) -> str:
    """``https://Example.com/path`` -> ``https://example.com``."""
    try:
        parts = urlsplit(url or "")
    except ValueError:
        return ""
    if not parts.scheme or not parts.netloc:
        return ""
    return f"{parts.scheme}://{parts.netloc}".lower()


def staff_origins() -> set[str]:
    """The app's own origin (PUBLIC_URL) plus the operator's static CORS_ALLOWED_ORIGINS."""
    candidates = [settings.PUBLIC_URL, *cors_conf.CORS_ALLOWED_ORIGINS]
    return {o for o in map(origin_of, candidates) if o}


def public_origins() -> set[str]:
    """Union of the active companies' allowed origins (C09), cached briefly."""
    cached = cache.get(PUBLIC_ORIGINS_CACHE_KEY)
    if cached is None:
        from apps.companies.models import Company

        found: set[str] = set()
        rows = Company.objects.filter(status="active").values_list("allowed_origins", flat=True)
        for origins in rows:
            found.update(o for o in map(origin_of, origins or []) if o)
        cached = sorted(found)
        cache.set(PUBLIC_ORIGINS_CACHE_KEY, cached, PUBLIC_ORIGINS_TTL)
    return set(cached)


def clear_public_origins_cache() -> None:
    cache.delete(PUBLIC_ORIGINS_CACHE_KEY)


class RequestIdMiddleware:
    """First middleware: one id per request, in logs, events, problem bodies and the response."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        incoming = request.headers.get("X-Request-Id", "")
        request_id = incoming if _REQUEST_ID_OK.match(incoming) else uuid.uuid4().hex
        request.request_id = request_id
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(
            request_id=request_id, method=request.method, path=sanitize_path(request.path)
        )
        response = self.get_response(request)
        response["X-Request-Id"] = request_id
        structlog.contextvars.clear_contextvars()
        return response


class AccessLogMiddleware:
    """One structured line per request; skips health probes."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        started = time.perf_counter()
        response = self.get_response(request)
        if request.path in SKIP_ACCESS_LOG:
            return response
        user = getattr(request, "user", None)
        ctx = getattr(request, "ctx", None)
        company = getattr(getattr(ctx, "company", None), "slug", None)
        log.info(
            "http.request",
            status=response.status_code,
            duration_ms=round((time.perf_counter() - started) * 1000, 1),
            user_id=str(user.pk) if getattr(user, "pk", None) else None,
            company=company,
            ip=client_ip(request),
            # names only: query values (notably ``search``) can hold phone numbers or emails
            query_keys=sorted(request.GET.keys()),
        )
        return response


class AuditSafetyNetMiddleware:
    """Innermost middleware: a successful write that recorded no event gets an ``api.mutation``
    event, so no change is ever missing from the log even if a service forgot to record one."""

    WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from core import events

        token = events.event_recorded.set(False)
        try:
            response = self.get_response(request)
            if (
                request.method in self.WRITE_METHODS
                and 200 <= response.status_code < 400
                and request.path.startswith("/api/")
                and not events.event_recorded.get()
                and response.get("Idempotent-Replay") != "true"
            ):
                events.record_event(
                    event_type="api.mutation",
                    request=request,
                    payload={
                        "method": request.method,
                        "path": sanitize_path(request.path),
                        "status": response.status_code,
                    },
                )
            return response
        finally:
            events.event_recorded.reset(token)


class DynamicCorsMiddleware(CorsMiddleware):
    """CORS decided per path (CONTRACTS section 4.21, C09).

    * public endpoints: the union of the active companies' allowed origins plus the app's own
      origins. A company's careers site is a cross-site reader, not a signed-in user, so it never
      gets credentials. The app's own origins (``PUBLIC_URL`` and ``CORS_ALLOWED_ORIGINS``, which
      already get credentials everywhere else) do: the SPA sends its cookies on every call, and the
      candidate status pages rely on the trusted-device cookie (AS-285). The origin is echoed,
      never ``*``.
    * every other endpoint: only the app's own origin (``PUBLIC_URL`` and ``CORS_ALLOWED_ORIGINS``),
      with credentials (the refresh cookie)

    The library supplies preflight handling and the header settings; the allow decision is made
    here because it depends on the request path.
    """

    def add_response_headers(self, request, response):
        if not self.is_enabled(request):
            return response
        patch_vary_headers(response, ("origin",))
        origin = request.headers.get("origin")
        if not origin:
            return response
        normalised = origin_of(origin)
        public = request.path_info.startswith(PUBLIC_PREFIX)
        own_origin = normalised in staff_origins()
        allowed = own_origin or (public and normalised in public_origins())
        if not normalised or not allowed:
            return response
        response[ACCESS_CONTROL_ALLOW_ORIGIN] = origin
        if own_origin:
            response[ACCESS_CONTROL_ALLOW_CREDENTIALS] = "true"
        if cors_conf.CORS_EXPOSE_HEADERS:
            response[ACCESS_CONTROL_EXPOSE_HEADERS] = ", ".join(cors_conf.CORS_EXPOSE_HEADERS)
        if request.method == "OPTIONS":
            response[ACCESS_CONTROL_ALLOW_HEADERS] = ", ".join(cors_conf.CORS_ALLOW_HEADERS)
            response[ACCESS_CONTROL_ALLOW_METHODS] = ", ".join(cors_conf.CORS_ALLOW_METHODS)
            if cors_conf.CORS_PREFLIGHT_MAX_AGE:
                response[ACCESS_CONTROL_MAX_AGE] = str(cors_conf.CORS_PREFLIGHT_MAX_AGE)
        return response


def has_guard_bypass(request) -> bool:
    secret = settings.BROWSER_GUARD_BYPASS_SECRET
    supplied = request.headers.get("X-HRMS-Guard-Bypass", "")
    return bool(secret and supplied and hmac.compare_digest(supplied.encode(), secret.encode()))


def origin_is_trusted(request) -> bool:
    """True when the request's ``Origin`` is on the allow-list (the app's own origins), or the
    command-line bypass header is valid. ``Sec-Fetch-Site`` alone is not enough here."""
    if has_guard_bypass(request):
        return True
    origin = origin_of(request.headers.get("Origin", ""))
    return bool(origin) and origin in staff_origins()


def blocked_response(request):
    from core.errors.handler import _json_problem

    return _json_problem(
        request,
        403,
        "ORIGIN_NOT_ALLOWED",
        "Request blocked",
        "This request was blocked because it did not come from the HRMS site.",
    )


class BrowserOriginGuardMiddleware:
    """Refuse cross-site browser writes (CONTRACTS 4.21). Does nothing unless BROWSER_ORIGIN_GUARD.

    A write to ``/api/`` must come from the app: ``Sec-Fetch-Site`` same-origin or same-site, or an
    ``Origin`` on the allow-list. Public writes are stricter (section 6.7): the Origin must be the
    app's own, because careers sites may only read. Command-line clients send
    ``X-HRMS-Guard-Bypass: <BROWSER_GUARD_BYPASS_SECRET>``.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method in WRITE_METHODS:
            if (
                settings.COOKIE_ORIGIN_CHECK
                and request.path in COOKIE_AUTH_PATHS
                and not origin_is_trusted(request)
            ):
                return blocked_response(request)
            if (
                settings.BROWSER_ORIGIN_GUARD
                and request.path.startswith(API_PREFIX)
                and not self._allowed(request)
            ):
                return blocked_response(request)
        return self.get_response(request)

    @staticmethod
    def _allowed(request) -> bool:
        if has_guard_bypass(request):
            return True
        origin = origin_of(request.headers.get("Origin", ""))
        site = request.headers.get("Sec-Fetch-Site", "").lower()
        own = origin_of(settings.PUBLIC_URL)
        if request.path.startswith(PUBLIC_PREFIX):
            return origin == own or (not origin and site == "same-origin")
        if site in {"same-origin", "same-site"}:
            return True
        return bool(origin) and origin in staff_origins()
