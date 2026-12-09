"""Base API views (CONTRACTS section 4.5).

BaseAPIView      JWT auth, problem+json, idempotency for writes
GlobalAPIView    /api/v1/...            authenticated user, no company
CompanyAPIView   /api/v1/c/<company>/   resolves ``request.ctx`` (membership recomputed per request)
PublicAPIView    /api/v1/public/...     no auth, per-IP rate limit, never sets ``request.ctx``
"""

from __future__ import annotations

import functools

import structlog
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.db import transaction
from django.http import Http404
from rest_framework import exceptions as drf
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.views import APIView

from core import idempotency
from core.errors import DomainError, Forbidden, Unauthenticated
from core.ratelimit import check_or_raise, client_ip
from core.tenancy import build_context, get_active_company

log = structlog.get_logger("hrms.views")

WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
PUBLIC_RATE_LIMIT = 120  # per IP per minute (CONTRACTS section 4.13)


def _is_client_error(exc: Exception) -> bool:
    """A refusal the caller caused (4xx): validation, permission, rate limit, state conflict.

    These keep what the handler already wrote: failed-attempt counters, rate-limit buckets and
    lockouts must survive the refusal (OWASP A07/API4). Services guard their own multi-step state
    changes with ``atomic()``, so a refusal never leaves half a change behind.
    """
    if isinstance(exc, DomainError):
        return exc.http_status < 500
    if isinstance(exc, drf.APIException):
        return exc.status_code < 500
    return isinstance(exc, (Http404, DjangoPermissionDenied))


class BaseAPIView(APIView):
    idempotent: bool = True  # set False only on the documented exemptions (CONTRACTS section 4.9)
    # Every write (POST/PUT/PATCH/DELETE) runs its handler in one transaction (BUG-U31-03): an
    # unexpected exception, a database error or a 5xx response rolls back every row, event and
    # queued ``on_commit`` job of that request; they run only after the commit. The idempotency
    # record, the throttles and the public rate limit run in ``initial``, outside it, so they are
    # kept. Set False only for a view that must commit before failing.
    atomic_writes: bool = True
    # A user who must change their password (C08, AS-11) may only reach views that set this True:
    # /me, password change, logout; anything else answers 403 PASSWORD_CHANGE_REQUIRED.
    allow_when_password_change_pending: bool = False
    permission_classes = [IsAuthenticated]

    # --- context hooks ---

    def perform_authentication(self, request) -> None:
        request.user  # noqa: B018 - evaluating it runs the authenticators
        self.resolve_context(request)

    def resolve_context(self, request) -> None:  # overridden by Company/Public views
        pass

    def idempotency_scope(self, request) -> str:
        user = request.user
        return str(user.pk) if getattr(user, "pk", None) else f"anon:{client_ip(request)}"

    # --- request lifecycle ---

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)  # auth, permissions, throttles
        user = request.user
        if getattr(user, "pk", None):
            structlog.contextvars.bind_contextvars(user_id=str(user.pk))
            if getattr(user, "must_change_password", False) and not (
                self.allow_when_password_change_pending
            ):
                raise Forbidden(
                    "You must change your password before you can continue.",
                    code="PASSWORD_CHANGE_REQUIRED",
                )
        if request.method in WRITE_METHODS and self.idempotent:
            self._idempotency = idempotency.begin(request, scope=self.idempotency_scope(request))
        if request.method in WRITE_METHODS and self.atomic_writes:
            self._wrap_handler_in_transaction(request.method.lower())

    def _wrap_handler_in_transaction(self, name: str) -> None:
        handler = getattr(self, name, None)
        if handler is None:
            return

        @functools.wraps(handler)
        def atomic_handler(*args, **kwargs):
            refusal: Exception | None = None
            with transaction.atomic():
                # First commit hook: once it has run the data is durable, whatever a later hook or
                # the response step does (see ``finalize_response``).
                transaction.on_commit(self._mark_committed)
                try:
                    response = handler(*args, **kwargs)
                except Exception as exc:
                    if not _is_client_error(exc):
                        raise  # leaving the block rolls everything back
                    refusal = exc
                else:
                    if getattr(response, "status_code", 200) >= 500:
                        transaction.set_rollback(True)
            if refusal is not None:
                raise refusal
            return response

        setattr(self, name, atomic_handler)

    def _mark_committed(self) -> None:
        self._tx_committed = True

    def handle_exception(self, exc):
        if isinstance(exc, idempotency.Replay):
            return exc.response
        return super().handle_exception(exc)

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        active = getattr(self, "_idempotency", None)
        if active is not None:
            # A 5xx normally frees the key so the client can retry. If the handler's transaction
            # already committed, a retry would repeat the write: keep the key and the answer.
            idempotency.finish(active, response, committed=getattr(self, "_tx_committed", False))
            self._idempotency = None
        return response


class GlobalAPIView(BaseAPIView):
    """Authenticated user, no company in the path. Use ``require_global_permission``."""

    def resolve_context(self, request) -> None:
        if not getattr(request.user, "pk", None):
            raise Unauthenticated("Please sign in to continue.")


class CompanyAPIView(BaseAPIView):
    """``/api/v1/c/<company>/...``: ``request.ctx`` is a ``CompanyContext``.

    unknown slug -> 404 NOT_FOUND; not a member (and not a technical admin) -> 403
    COMPANY_ACCESS_DENIED. The membership is re-read on every request, so removing access applies
    at once.
    """

    def resolve_context(self, request) -> None:
        user = request.user
        if not getattr(user, "pk", None):
            raise Unauthenticated("Please sign in to continue.")
        company = get_active_company(self.kwargs["company"])
        ctx = build_context(user, company)
        request.ctx = ctx
        request._request.ctx = ctx  # read by the access-log and audit middleware
        structlog.contextvars.bind_contextvars(company=company.slug)


class PublicAPIView(BaseAPIView):
    """Candidate-facing endpoints: no authentication, limited per IP, no company context."""

    authentication_classes: list = []
    permission_classes = [AllowAny]

    def idempotency_scope(self, request) -> str:
        return f"public:{client_ip(request)}"

    def initial(self, request, *args, **kwargs):
        ip = client_ip(request) or "unknown"
        check_or_raise(f"public:{ip}", limit=PUBLIC_RATE_LIMIT, window_seconds=60)
        super().initial(request, *args, **kwargs)
        # A public response never carries staff caches or session state.
        self.headers["Cache-Control"] = "no-store"
