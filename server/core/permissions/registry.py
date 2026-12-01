"""Permission registry (CONTRACTS section 4.6).

Each app's ``permissions.py`` declares ``PERMISSIONS``, ``ROLE_GRANTS`` and ``PANEL_GRANTS`` (and
optionally ``PANEL_ALSO_GRANTS``: the part of ``PANEL_GRANTS`` that role bundles may hold too). The
registry loads every app in ``HRMS_APPS`` once, checks the declarations (duplicate key, grant of an
undeclared key, unknown role, panel key inside a role bundle) and answers ``resolve_permissions``.
Nobody edits a central list. ``reload()`` is for tests.
"""

from __future__ import annotations

import threading
from importlib import import_module
from typing import TYPE_CHECKING, Any

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from core.permissions.roles import ROLES, TECHNICAL_ADMIN_ROLE

if TYPE_CHECKING:  # pragma: no cover
    from apps.accounts.models import User
    from apps.companies.models import Company
# PERMISSION_KEYS, ROLE_BUNDLES, PANEL_KEYS and PANEL_ALSO_KEYS are lazy module attributes
# (see __getattr__ below).
__all__ = ["ROLES", "describe", "reload", "resolve_permissions", "roles_to_permissions"]

_lock = threading.Lock()
_state: dict[str, Any] | None = None


def _load() -> dict[str, Any]:
    descriptions: dict[str, str] = {}
    owner: dict[str, str] = {}
    grants: dict[str, set[str]] = {role: set() for role in ROLES}
    panel: set[str] = set()
    panel_also: set[str] = set()
    granted_by: list[tuple[str, str, set[str]]] = []

    for name in settings.HRMS_APPS:
        module_name = f"apps.{name}.permissions"
        module = import_module(module_name)
        for key, label in getattr(module, "PERMISSIONS", []):
            if key in descriptions:
                raise ImproperlyConfigured(
                    f"Permission key '{key}' is declared twice ({owner[key]} and {name})"
                )
            descriptions[key] = label
            owner[key] = name
        for role, keys in getattr(module, "ROLE_GRANTS", {}).items():
            if role not in ROLES:
                raise ImproperlyConfigured(
                    f"{module_name}: ROLE_GRANTS names unknown role '{role}' "
                    f"(known: {', '.join(ROLES)})"
                )
            granted_by.append((name, role, set(keys)))
            grants[role] |= set(keys)
        panel |= set(getattr(module, "PANEL_GRANTS", set()))
        panel_also |= set(getattr(module, "PANEL_ALSO_GRANTS", set()))

    all_keys = frozenset(descriptions)
    for name, role, keys in granted_by:
        undeclared = keys - all_keys
        if undeclared:
            raise ImproperlyConfigured(
                f"apps.{name}.permissions grants undeclared key(s) to {role}: {sorted(undeclared)}"
            )
    undeclared_panel = panel - all_keys
    if undeclared_panel:
        raise ImproperlyConfigured(
            f"PANEL_GRANTS names undeclared key(s): {sorted(undeclared_panel)}"
        )
    stray_also = panel_also - panel
    if stray_also:
        raise ImproperlyConfigured(
            f"PANEL_ALSO_GRANTS must also be listed in PANEL_GRANTS: {sorted(stray_also)}"
        )
    for role, keys in grants.items():
        # A key may be in a role bundle and in PANEL_GRANTS only if it is declared "panel-also".
        # Panel-only keys (applications.read_panel, interviews.decide, salary.forward) are held
        # per job by the panel and never by a role.
        leaked = (keys & panel) - panel_also
        if leaked:
            raise ImproperlyConfigured(
                f"Panel keys must not be in a role bundle ({role}): {sorted(leaked)}. "
                "Panel keys are held per job by that job's panel members only."
            )
    return {
        "keys": all_keys,
        "descriptions": descriptions,
        "bundles": {role: frozenset(keys) for role, keys in grants.items()},
        "panel": frozenset(panel),
        "panel_also": frozenset(panel_also),
    }


def _get() -> dict[str, Any]:
    global _state
    if _state is None:
        with _lock:
            if _state is None:
                _state = _load()
    return _state


def reload() -> None:
    """Forget the loaded registry and load it again (tests; never needed at runtime)."""
    global _state
    with _lock:
        _state = None
    _get()


def __getattr__(
    name: str,
):  # lazy module attributes: PERMISSION_KEYS, ROLE_BUNDLES, PANEL_KEYS, PANEL_ALSO_KEYS
    state = _get()
    if name == "PERMISSION_KEYS":
        return state["keys"]
    if name == "ROLE_BUNDLES":
        return state["bundles"]
    if name == "PANEL_KEYS":
        return state["panel"]
    if name == "PANEL_ALSO_KEYS":
        return state["panel_also"]
    raise AttributeError(name)


def describe(key: str) -> str:
    try:
        return _get()["descriptions"][key]
    except KeyError:
        raise KeyError(f"Unknown permission key '{key}'") from None


def resolve_permissions(user: User, company: Company) -> tuple[frozenset[str], frozenset[str]]:
    """Roles and permission keys of ``user`` in ``company``. Recomputed on every call (no cache)."""
    state = _get()
    if user is None or not getattr(user, "is_authenticated", False) or not user.is_active:
        return frozenset(), frozenset()
    if user.is_technical_admin:
        return frozenset({TECHNICAL_ADMIN_ROLE}), state["keys"]
    from apps.accounts.models import CompanyMembership

    membership = CompanyMembership.objects.filter(
        user=user, company=company, status="active"
    ).first()
    if membership is None or company.status != "active":
        return frozenset(), frozenset()
    return roles_to_permissions(membership.roles)


def roles_to_permissions(roles) -> tuple[frozenset[str], frozenset[str]]:
    bundles = _get()["bundles"]
    perms: set[str] = set()
    for role in roles:
        perms |= bundles.get(role, frozenset())
    return frozenset(roles), frozenset(perms)
