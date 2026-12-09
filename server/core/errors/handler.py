"""DRF exception handler producing problem+json (CONTRACTS section 4.3)."""

from __future__ import annotations

import uuid
from typing import Any

import structlog
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.core.exceptions import (
    RequestDataTooBig,
    TooManyFieldsSent,
    TooManyFilesSent,
)
from django.db import IntegrityError
from django.http import Http404, HttpRequest, JsonResponse
from rest_framework import exceptions as drf
from rest_framework.response import Response

from core.errors import DomainError, RateLimited

log = structlog.get_logger("hrms.errors")

PROBLEM_CONTENT_TYPE = "application/problem+json"

_GENERIC_DETAIL = (
    "Something went wrong on our side. Please try again. "
    "If it keeps happening, tell the administrator the reference shown."
)


def current_request_id(request: Any = None) -> str:
    """The request id bound by RequestIdMiddleware, or a fresh one outside a request."""
    raw = getattr(request, "request_id", None)
    if not raw:
        inner = getattr(request, "_request", None)
        raw = getattr(inner, "request_id", None)
    if not raw:
        raw = structlog.contextvars.get_contextvars().get("request_id")
    return str(raw) if raw else uuid.uuid4().hex


def _flatten(errors: Any, prefix: str = "") -> dict[str, list[str]]:
    """Turn DRF's nested error structure into ``{"a.b.0.c": ["message"]}``."""
    out: dict[str, list[str]] = {}
    if isinstance(errors, dict):
        for key, value in errors.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            out.update(_flatten(value, path))
    elif isinstance(errors, list):
        if errors and all(isinstance(item, (dict, list)) for item in errors if item):
            for index, item in enumerate(errors):
                if item:
                    path = f"{prefix}.{index}" if prefix else str(index)
                    out.update(_flatten(item, path))
        else:
            out.setdefault(prefix or "non_field_errors", []).extend(str(item) for item in errors)
    else:
        out.setdefault(prefix or "non_field_errors", []).append(str(errors))
    return out


def problem(
    *,
    status: int,
    code: str,
    title: str,
    detail: str,
    trace_id: str,
    field_errors: dict | None = None,
    headers: dict | None = None,
) -> Response:
    body: dict[str, Any] = {"code": code, "title": title, "detail": detail, "trace_id": trace_id}
    if field_errors:
        body["field_errors"] = field_errors
    response = Response(body, status=status, content_type=PROBLEM_CONTENT_TYPE)
    response["X-Request-Id"] = trace_id
    for name, value in (headers or {}).items():
        response[name] = value
    return response


_DRF_CODES = {
    400: ("VALIDATION_ERROR", "Some details need attention"),
    401: ("NOT_AUTHENTICATED", "Sign in required"),
    403: ("FORBIDDEN", "Not allowed"),
    404: ("NOT_FOUND", "Not found"),
    405: ("METHOD_NOT_ALLOWED", "Method not allowed"),
    406: ("NOT_ACCEPTABLE", "Cannot produce that format"),
    415: ("UNSUPPORTED_MEDIA_TYPE", "Unsupported content type"),
    429: ("RATE_LIMITED", "Too many requests"),
}


def problem_exception_handler(exc: Exception, context: dict) -> Response:
    request = context.get("request")
    trace_id = current_request_id(request)

    if isinstance(exc, DomainError):
        if exc.http_status < 500:
            log.info("request.domain_error", code=exc.code, status=exc.http_status)
        else:
            log.error("request.domain_error", code=exc.code, status=exc.http_status)
        headers = {}
        if isinstance(exc, RateLimited) and exc.retry_after:
            headers["Retry-After"] = str(exc.retry_after)
        if exc.http_status == 401:
            headers["WWW-Authenticate"] = "Bearer"
        return problem(
            status=exc.http_status,
            code=exc.code,
            title=exc.title,
            detail=exc.detail,
            trace_id=trace_id,
            field_errors=_flatten(exc.field_errors) if exc.field_errors else None,
            headers=headers,
        )

    if isinstance(exc, drf.ValidationError):
        flat = _flatten(exc.detail)
        log.info("request.validation_error", fields=sorted(flat))
        return problem(
            status=400,
            code="VALIDATION_ERROR",
            title="Some details need attention",
            detail="Please correct the highlighted fields and try again.",
            trace_id=trace_id,
            field_errors=flat,
        )

    if isinstance(exc, (Http404, drf.NotFound)):
        return problem(
            status=404,
            code="NOT_FOUND",
            title="Not found",
            detail="We could not find what you asked for.",
            trace_id=trace_id,
        )

    if isinstance(exc, (DjangoPermissionDenied, drf.PermissionDenied)):
        return problem(
            status=403,
            code="FORBIDDEN",
            title="Not allowed",
            detail="You do not have permission to do this.",
            trace_id=trace_id,
        )

    if isinstance(exc, (drf.NotAuthenticated, drf.AuthenticationFailed)):
        return problem(
            status=401,
            code="NOT_AUTHENTICATED",
            title="Sign in required",
            detail="Please sign in to continue.",
            trace_id=trace_id,
            headers={"WWW-Authenticate": "Bearer"},
        )

    if isinstance(exc, drf.Throttled):
        wait = int(exc.wait) if exc.wait else None
        return problem(
            status=429,
            code="RATE_LIMITED",
            title="Too many requests",
            detail=(
                f"Too many attempts. Please wait {wait} seconds and try again."
                if wait
                else "Too many attempts. Please wait a little and try again."
            ),
            trace_id=trace_id,
            headers={"Retry-After": str(wait)} if wait else None,
        )

    if isinstance(exc, (RequestDataTooBig, TooManyFieldsSent, TooManyFilesSent)):
        # Over the body-size or field/file-count caps: a client error, not a fault.
        log.warning("request.payload_too_large", exc_type=type(exc).__name__)
        return problem(
            status=413,
            code="PAYLOAD_TOO_LARGE",
            title="Request too large",
            detail="The request is larger than the server accepts. Send less data and try again.",
            trace_id=trace_id,
        )

    if isinstance(exc, IntegrityError):
        log.warning("request.integrity_error", exc_type=type(exc).__name__)
        return problem(
            status=409,
            code="CONFLICT",
            title="This conflicts with the current state",
            detail="This change conflicts with existing data. Refresh and try again.",
            trace_id=trace_id,
        )

    if isinstance(exc, drf.APIException) and exc.status_code < 500:
        code, title = _DRF_CODES.get(
            exc.status_code, ("BAD_REQUEST", "Request could not be completed")
        )
        if isinstance(exc, drf.ParseError):
            code, title = "VALIDATION_ERROR", "The request body could not be read"
        return problem(
            status=exc.status_code,
            code=code,
            title=title,
            detail="The request could not be processed. Check it and try again.",
            trace_id=trace_id,
        )

    log.error("request.unhandled_error", exc_info=exc, exc_type=type(exc).__name__)
    return problem(
        status=500,
        code="INTERNAL_ERROR",
        title="Something went wrong",
        detail=_GENERIC_DETAIL,
        trace_id=trace_id,
    )


# --- Django-level handlers for URLs that never reach DRF (unknown path, crash in middleware) ---


def _json_problem(request: HttpRequest, status: int, code: str, title: str, detail: str):
    trace_id = current_request_id(request)
    response = JsonResponse(
        {"code": code, "title": title, "detail": detail, "traceId": trace_id},
        status=status,
        content_type=PROBLEM_CONTENT_TYPE,
    )
    response["X-Request-Id"] = trace_id
    return response


def not_found_view(request: HttpRequest, exception: Exception | None = None):
    return _json_problem(
        request, 404, "NOT_FOUND", "Not found", "We could not find what you asked for."
    )


def server_error_view(request: HttpRequest):
    return _json_problem(request, 500, "INTERNAL_ERROR", "Something went wrong", _GENERIC_DETAIL)
