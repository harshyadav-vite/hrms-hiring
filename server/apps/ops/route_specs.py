"""Route specs for the technical admin's operations screens (health, jobs, backups, event log)."""

from __future__ import annotations

import uuid

from tests.integration.route_spec import RouteSpec


def random_id(_company) -> dict:
    return {"id": str(uuid.uuid4())}


ROUTE_SPECS = [
    RouteSpec("ops:health", ("GET",), access="permission", permission="system.health.view"),
    RouteSpec("ops:job-runs", ("GET",), access="permission", permission="system.health.view"),
    RouteSpec("ops:failed-jobs", ("GET",), access="permission", permission="system.health.view"),
    RouteSpec(
        "ops:failed-job-retry",
        ("POST",),
        access="permission",
        permission="system.health.view",
        url_kwargs=random_id,
        object_scoped=True,
    ),
    RouteSpec(
        "ops:failed-job-resolve",
        ("POST",),
        access="permission",
        permission="system.health.view",
        url_kwargs=random_id,
        object_scoped=True,
    ),
    RouteSpec("ops:backups", ("GET",), access="permission", permission="system.health.view"),
    RouteSpec("ops:events", ("GET",), access="permission", permission="events.view"),
    RouteSpec("ops:events-export", ("GET",), access="permission", permission="events.view"),
]
