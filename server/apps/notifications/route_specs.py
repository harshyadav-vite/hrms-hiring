"""Route specs for notifications: each user reads and changes only their own."""

from __future__ import annotations

import uuid

from tests.integration.route_spec import RouteSpec


def random_id(_company) -> dict:
    return {"id": str(uuid.uuid4())}


ROUTE_SPECS = [
    RouteSpec("notifications:list", ("GET",), access="signed_in"),
    RouteSpec("notifications:unread-count", ("GET",), access="signed_in"),
    RouteSpec("notifications:read-all", ("POST",), access="signed_in"),
    RouteSpec("notifications:preferences", ("GET", "PUT"), access="signed_in"),
    RouteSpec(
        "notifications:read",
        ("POST",),
        access="signed_in",
        url_kwargs=random_id,
        object_scoped=True,
    ),
]
