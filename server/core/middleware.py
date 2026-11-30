"""Middleware (CONTRACTS section 4.21): request id, access log. Later checkpoints add the rest."""

from __future__ import annotations

import re
import time
import uuid

import structlog

from core.clientip import client_ip
from core.logging import sanitize_path

_REQUEST_ID_OK = re.compile(r"^[A-Za-z0-9_\-]{8,64}$")
log = structlog.get_logger("hrms.access")

SKIP_ACCESS_LOG = ("/healthz", "/readyz")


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
        )
        return response
