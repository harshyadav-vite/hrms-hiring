"""Route specs for accounts: sign-in and session endpoints, /me, password change, admin users."""

from __future__ import annotations

import uuid

from tests.integration.route_spec import RouteSpec

PASSWORD = "Victim-Passphrase-2026!"


def new_user(_company) -> dict:
    """A throw-away user for an admin route (the technical admin may change or deactivate it)."""
    from apps.accounts.models import User

    tag = uuid.uuid4().hex[:10]
    user = User.objects.create_user(
        f"victim-{tag}@example.test", PASSWORD, full_name="Sweep Victim", employee_id=f"SW{tag}"
    )
    return {"id": str(user.pk)}


ROUTE_SPECS: list[RouteSpec] = [
    RouteSpec("accounts:auth-login", ("POST",), access="signed_out"),
    RouteSpec("accounts:auth-refresh", ("POST",), access="signed_out"),
    RouteSpec("accounts:auth-logout", ("POST",), access="signed_out"),
    RouteSpec("accounts:password-forgot", ("POST",), access="signed_out"),
    RouteSpec("accounts:password-reset", ("POST",), access="signed_out"),
    RouteSpec("accounts:password-change", ("POST",), access="signed_in"),
    RouteSpec("accounts:me", ("GET",), access="signed_in"),
    RouteSpec("accounts:users", ("GET", "POST"), access="permission", permission="users.manage"),
    RouteSpec("accounts:users-export", ("GET",), access="permission", permission="users.manage"),
    RouteSpec(
        "accounts:users-bulk-deactivate", ("POST",), access="permission", permission="users.manage"
    ),
    RouteSpec(
        "accounts:user",
        ("GET", "PATCH"),
        access="permission",
        permission="users.manage",
        url_kwargs=new_user,
        object_scoped=True,
    ),
    RouteSpec(
        "accounts:user-companies",
        ("PUT",),
        access="permission",
        permission="users.manage",
        url_kwargs=new_user,
        object_scoped=True,
    ),
    RouteSpec(
        "accounts:user-deactivate",
        ("POST",),
        access="permission",
        permission="users.manage",
        url_kwargs=new_user,
        object_scoped=True,
    ),
    RouteSpec(
        "accounts:user-reactivate",
        ("POST",),
        access="permission",
        permission="users.manage",
        url_kwargs=new_user,
        object_scoped=True,
    ),
    RouteSpec(
        "accounts:user-reset-password",
        ("POST",),
        access="permission",
        permission="users.manage",
        url_kwargs=new_user,
        object_scoped=True,
    ),
]
