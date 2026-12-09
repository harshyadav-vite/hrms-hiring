"""Route specs for the interviews API (U18 sweeps).

Interview rows are reached through their application, so ids come from real rows of the caller's
company. The public routes carry a status token and a trusted-device cookie.
"""

from __future__ import annotations

from apps.applications.factories import ApplicationFactory
from apps.interviews.factories import InterviewBatchFactory, InterviewFactory
from apps.interviews.models import Interview, InterviewBatch
from apps.jobs.factories import JobPostFactory
from tests.integration.route_spec import RouteSpec


def _interview(company) -> Interview:
    found = Interview.objects.filter(application__company=company).order_by("created_at").first()
    if found is not None:
        return found
    job = JobPostFactory(company=company, state="published")
    return InterviewFactory(application=ApplicationFactory(job_post=job, stage="interview"))


def by_id(company) -> dict:
    return {"id": str(_interview(company).pk)}


def application_id(company) -> dict:
    return {"id": str(_interview(company).application_id)}


def batch_id(company) -> dict:
    found = InterviewBatch.objects.filter(job_post__company=company).order_by("created_at").first()
    if found is None:
        found = InterviewBatchFactory(job_post=JobPostFactory(company=company, state="published"))
    return {"id": str(found.pk)}


def _spec(name: str, methods: tuple[str, ...], permission: str, **kw) -> RouteSpec:
    return RouteSpec(
        f"interviews:{name}", methods, access="permission", permission=permission, **kw
    )


ROUTE_SPECS = [
    _spec("interviews", ("GET",), "interviews.view"),
    _spec(
        "bulk-schedule",
        ("POST",),
        "interviews.manage",
        body={"roundNo": 1, "mode": "virtual", "meetingUrl": "https://meet.example.test/x"},
    ),
    _spec("bulk-schedule-preview", ("POST",), "interviews.manage"),
    _spec("interview", ("PATCH",), "interviews.manage", url_kwargs=by_id, object_scoped=True),
    _spec(
        "interview-postpone",
        ("POST",),
        "interviews.manage",
        url_kwargs=by_id,
        object_scoped=True,
        body={"reason": "u21 probe"},
    ),
    _spec(
        "interview-cancel",
        ("POST",),
        "interviews.manage",
        url_kwargs=by_id,
        object_scoped=True,
        body={"reason": "u21 probe"},
    ),
    _spec(
        "interview-response",
        ("POST",),
        "interviews.manage",
        url_kwargs=by_id,
        object_scoped=True,
        body={"response": "confirmed"},
    ),
    _spec(
        "application-interviews",
        ("POST",),
        "interviews.manage",
        url_kwargs=application_id,
        object_scoped=True,
        body={
            "roundNo": 1,
            "startsAt": "2030-01-01T05:00:00Z",
            "mode": "virtual",
            "meetingUrl": "https://meet.example.test/x",
        },
    ),
    # Interview day (U25). Decide and forward are panel keys: no role holds them, so only a panel
    # member of the job (and the technical admin) gets past the permission check.
    _spec("batch", ("GET",), "interviews.view", url_kwargs=batch_id, object_scoped=True),
    _spec(
        "interview-attendance",
        ("POST",),
        "interviews.attendance",
        url_kwargs=by_id,
        object_scoped=True,
        body={"attendance": "present"},
    ),
    _spec(
        "interview-packet",
        ("GET",),
        "interviews.packet.view",
        url_kwargs=by_id,
        object_scoped=True,
    ),
    _spec(
        "application-packet",
        ("GET",),
        "interviews.packet.view",
        url_kwargs=application_id,
        object_scoped=True,
    ),
    _spec(
        "interview-decision",
        ("POST",),
        "interviews.decide",
        url_kwargs=by_id,
        object_scoped=True,
        body={"decision": "qualified", "score": 7.5, "panelPresentIds": []},
    ),
    _spec(
        "interview-negotiated-salary",
        ("POST",),
        "salary.forward",
        url_kwargs=by_id,
        object_scoped=True,
        body={"amount": 100000, "basis": "per_annum"},
    ),
    _spec(
        "application-negotiated-salary",
        ("GET",),
        "salary.view",
        url_kwargs=application_id,
        object_scoped=True,
    ),
    RouteSpec(
        "interviews:public-ics",
        ("GET",),
        access="public",
        object_scoped=True,
        url_kwargs=lambda company: {"token": "u21-probe", "id": str(_interview(company).pk)},
        note="Status token and trusted device in the endpoint: an unknown token is 404.",
    ),
    RouteSpec(
        "interviews:public-confirm",
        ("POST",),
        access="public",
        object_scoped=True,
        url_kwargs=lambda company: {"token": "u21-probe", "id": str(_interview(company).pk)},
    ),
    RouteSpec(
        "interviews:public-decline",
        ("POST",),
        access="public",
        object_scoped=True,
        url_kwargs=lambda company: {"token": "u21-probe", "id": str(_interview(company).pk)},
    ),
]
