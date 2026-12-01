"""Base API views (CONTRACTS section 4.5).

BaseAPIView      JWT auth, problem+json, idempotency for writes
GlobalAPIView    /api/v1/...            authenticated user, no company
CompanyAPIView   /api/v1/c/<company>/   resolves ``request.ctx`` (membership recomputed per request)
PublicAPIView    /api/v1/public/...     no auth, per-IP rate limit, never sets ``request.ctx``
"""

from __future__ import annotations

import structlog
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.views import APIView

from core import idempotency
from core.errors import Forbidden, Unauthenticated
from core.ratelimit import check_or_raise, client_ip
from core.tenancy import build_context, get_active_company

log = structlog.get_logger("hrms.views")

WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
PUBLIC_RATE_LIMIT = 120  # per IP per minute (CONTRACTS section 4.13)


class BaseAPIView(APIView):
    idempotent: bool = True  # set False only on the documented exemptions (CONTRACTS section 4.9)
    # A user who must change their password (C08, AS-11) may only reach views that set this True:
    # /me, password change, logout. Everything else answers 403 PASSWORD_CHANGE_REQUIRED.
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

    def handle_exception(self, exc):
        if isinstance(exc, idempotency.Replay):
            return exc.response
        return super().handle_exception(exc)

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        active = getattr(self, "_idempotency", None)
        if active is not None:
            idempotency.finish(active, response)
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
