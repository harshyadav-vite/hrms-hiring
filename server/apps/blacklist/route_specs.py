"""Route specs for the blacklist API (U18 sweeps). One permission, ``blacklist.manage``."""

from __future__ import annotations

from apps.blacklist.factories import BlacklistEntryFactory
from tests.integration.route_spec import RouteSpec

KEY = "blacklist.manage"
GLOBAL = "K01: blacklist entries apply across all companies; only the URL is per company (AS-10)"
REASON_PROBE = {"reason": "u19 probe"}


def entry_for(company) -> str:
    """The id of one real, active entry (find or create). Entries are global (K01)."""
    from apps.blacklist.models import BlacklistEntry

    found = BlacklistEntry.objects.filter(removed_at__isnull=True).first()
    return str((found or BlacklistEntryFactory(added_in_company=company)).pk)


def by_id(company) -> dict:
    return {"id": entry_for(company)}


ROUTE_SPECS: list[RouteSpec] = [
    RouteSpec("blacklist:list", ("GET",), access="permission", permission=KEY),
    RouteSpec("blacklist:list", ("POST",), access="permission", permission=KEY),
    RouteSpec("blacklist:export", ("GET",), access="permission", permission=KEY),
    RouteSpec("blacklist:bulk-remove", ("POST",), access="permission", permission=KEY),
    RouteSpec(
        "blacklist:remove",
        ("POST",),
        access="permission",
        permission=KEY,
        url_kwargs=by_id,
        object_scoped=True,
        global_object=GLOBAL,
        body=REASON_PROBE,
    ),
    RouteSpec(
        "blacklist:open-applications",
        ("GET",),
        access="permission",
        permission=KEY,
        url_kwargs=by_id,
        object_scoped=True,
        global_object=GLOBAL,
    ),
]
