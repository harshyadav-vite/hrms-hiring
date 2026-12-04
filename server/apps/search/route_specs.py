"""Route specs for the global search (U18 sweeps): any member of the company."""

from __future__ import annotations

from tests.integration.route_spec import RouteSpec

ROUTE_SPECS: list[RouteSpec] = [
    RouteSpec(
        "search:search",
        ("GET",),
        access="member",
        note="Rows are scoped by visible_applications / visible_jobs; 60/min per user.",
    ),
]
