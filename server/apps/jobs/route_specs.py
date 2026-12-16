"""Route specs for the jobs API (U18 sweeps).

Per-job routes resolve the job through ``apps.jobs.scoping``: a user without the key gets 403
(permission class) and a job outside their scope is 404. ``GET jobs/<id>`` and
``GET jobs/<id>/reviews`` are panel-capable: a person on the job's panel may read them without
``jobs.view`` (read-only), so they are declared ``member``; the object-level rule is covered by
the jobs tests.
"""

from __future__ import annotations

from apps.jobs.factories import JobPostFactory
from tests.integration.route_spec import RouteSpec

FUTURE = "2099-12-31"


def job_kwargs(company) -> dict:
    """The id of a real draft job post of ``company`` (a new one each call)."""
    return {"id": str(JobPostFactory(company=company, state="draft").pk)}


def _spec(name: str, method: str, permission: str, **kwargs) -> RouteSpec:
    return RouteSpec(
        f"jobs:{name}",
        (method,),
        access="permission",
        permission=permission,
        url_kwargs=job_kwargs,
        object_scoped=True,
        **kwargs,
    )


PANEL_PROBE = {"panelIds": [], "scoreMax": 10, "rounds": [{"name": "Interview"}]}

ROUTE_SPECS: list[RouteSpec] = [
    RouteSpec("jobs:job-list", ("GET",), access="permission", permission="jobs.view"),
    RouteSpec("jobs:job-list", ("POST",), access="permission", permission="jobs.create"),
    RouteSpec("jobs:job-export", ("GET",), access="permission", permission="jobs.view"),
    RouteSpec(
        "jobs:eligible-requisitions", ("GET",), access="permission", permission="jobs.create"
    ),
    RouteSpec("jobs:people", ("GET",), access="permission", permission="jobs.create"),
    RouteSpec(
        "jobs:rehire-defaults", ("GET",), access="permission", permission="jobs.defaults.manage"
    ),
    RouteSpec(
        "jobs:rehire-defaults",
        ("PUT",),
        access="permission",
        permission="jobs.defaults.manage",
        body={"stageTemplateId": None, "formTemplateId": None, "visibility": "link_only"},
    ),
    RouteSpec("jobs:bulk-close", ("POST",), access="permission", permission="jobs.publish"),
    RouteSpec("jobs:bulk-pause", ("POST",), access="permission", permission="jobs.publish"),
    RouteSpec(
        "jobs:job-detail",
        ("GET",),
        access="member",
        url_kwargs=job_kwargs,
        object_scoped=True,
        note="panel members read it; everyone else needs jobs.view on the job (scoping)",
    ),
    RouteSpec(
        "jobs:job-reviews",
        ("GET",),
        access="member",
        url_kwargs=job_kwargs,
        object_scoped=True,
        note="same rule as the detail",
    ),
    _spec("job-detail", "PATCH", "jobs.create"),
    _spec("job-panel", "PUT", "jobs.create", body=PANEL_PROBE),
    _spec("job-settings", "PATCH", "jobs.create"),
    _spec("job-clone", "POST", "jobs.create"),
    _spec("job-qr-png", "GET", "jobs.view"),
    _spec("job-qr-svg", "GET", "jobs.view"),
    _spec("job-submit-review", "POST", "jobs.submit_review"),
    _spec("job-approve", "POST", "jobs.approve"),
    _spec("job-send-back", "POST", "jobs.approve", body={"comment": "Please add a salary band."}),
    _spec("job-publish", "POST", "jobs.publish"),
    _spec("job-pause", "POST", "jobs.publish"),
    _spec("job-resume", "POST", "jobs.publish"),
    _spec("job-close", "POST", "jobs.publish"),
    _spec("job-reopen", "POST", "jobs.publish", body={"closingDate": FUTURE}),
    _spec("job-archive", "POST", "jobs.publish"),
]
