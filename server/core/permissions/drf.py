"""DRF permission classes built from permission keys (CONTRACTS section 4.5).

    permission_classes = [require_permission("jobs.create")]

Each factory returns a class. A key that is not declared by any app raises ``ImproperlyConfigured``
on first use: a typo must never silently deny (or allow) everything.
"""

from __future__ import annotations

from django.core.exceptions import ImproperlyConfigured
from rest_framework.permissions import BasePermission

from core.errors import Forbidden
from core.permissions import registry

DENIED = "You do not have permission to do this."


def _check_declared(*keys: str) -> None:
    unknown = [k for k in keys if k not in registry.PERMISSION_KEYS]
    if unknown:
        raise ImproperlyConfigured(f"Unknown permission key(s): {unknown}")


def _company_ctx(request):
    ctx = getattr(request, "ctx", None)
    if ctx is None:
        raise ImproperlyConfigured(
            "require_permission needs a CompanyAPIView (no company context on this request)"
        )
    return ctx


def require_permission(key: str) -> type[BasePermission]:
    class RequirePermission(BasePermission):
        message = DENIED

        def has_permission(self, request, view) -> bool:
            _check_declared(key)
            if not _company_ctx(request).has(key):
                raise Forbidden(DENIED)
            return True

    RequirePermission.__name__ = f"RequirePermission[{key}]"
    return RequirePermission


def require_any_permission(*keys: str) -> type[BasePermission]:
    class RequireAnyPermission(BasePermission):
        message = DENIED

        def has_permission(self, request, view) -> bool:
            _check_declared(*keys)
            ctx = _company_ctx(request)
            if not any(ctx.has(k) for k in keys):
                raise Forbidden(DENIED)
            return True

    RequireAnyPermission.__name__ = f"RequireAnyPermission[{','.join(keys)}]"
    return RequireAnyPermission


def require_global_permission(key: str) -> type[BasePermission]:
    """Global (company-less) keys: technical admin only in this release."""

    class RequireGlobalPermission(BasePermission):
        message = DENIED

        def has_permission(self, request, view) -> bool:
            _check_declared(key)
            user = request.user
            if not (user and user.is_authenticated and user.is_technical_admin):
                raise Forbidden(DENIED)
            return True

    RequireGlobalPermission.__name__ = f"RequireGlobalPermission[{key}]"
    return RequireGlobalPermission
