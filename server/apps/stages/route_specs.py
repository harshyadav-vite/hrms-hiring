"""Route specs for the stages API (U18 sweeps).

``GET stages`` is open to ``applications.read`` or ``stages.manage`` and ``GET stage-templates`` to
``jobs.view`` or ``stages.manage``; the HR admin holds all of them, so the first key of each pair
gives the same allowed roles. ``pipeline-columns`` is panel-capable (a panel member reads it on a
job they sit on), so it is declared ``member``; the object rules are covered by the stages tests.
"""

from __future__ import annotations

from apps.jobs.factories import JobPostFactory
from apps.stages.factories import PipelineStageFactory, StageTemplateFactory
from tests.integration.route_spec import RouteSpec

MANAGE = "stages.manage"


def stage_kwargs(company) -> dict:
    return {"id": str(PipelineStageFactory(company=company).pk)}


def template_kwargs(company) -> dict:
    return {"id": str(StageTemplateFactory(company=company).pk)}


def job_kwargs(company) -> dict:
    return {"id": str(JobPostFactory(company=company, state="published").pk)}


def _manage(name: str, methods: tuple[str, ...], **kw) -> RouteSpec:
    return RouteSpec(f"stages:{name}", methods, access="permission", permission=MANAGE, **kw)


ROUTE_SPECS: list[RouteSpec] = [
    RouteSpec("stages:stages", ("GET",), access="permission", permission="applications.read"),
    _manage("stages", ("POST",), body={"name": "u23 probe"}),
    _manage("stage", ("PATCH",), url_kwargs=stage_kwargs, object_scoped=True, body={"name": "x"}),
    _manage("stage-deactivate", ("POST",), url_kwargs=stage_kwargs, object_scoped=True),
    _manage("stage-activate", ("POST",), url_kwargs=stage_kwargs, object_scoped=True),
    RouteSpec("stages:templates", ("GET",), access="permission", permission="jobs.view"),
    _manage("templates", ("POST",), body={"name": "u23 probe", "entries": ["applied"]}),
    _manage(
        "template",
        ("PATCH",),
        url_kwargs=template_kwargs,
        object_scoped=True,
        body={"name": "u23 probe"},
    ),
    RouteSpec(
        "stages:job-stage-template",
        ("PUT",),
        access="permission",
        permission="jobs.create",
        url_kwargs=job_kwargs,
        object_scoped=True,
        body={"stageTemplateId": None},
    ),
    RouteSpec(
        "stages:job-pipeline-columns",
        ("GET",),
        access="member",
        url_kwargs=job_kwargs,
        object_scoped=True,
        note="Panel members read it on jobs they sit on; staff need applications.read.",
    ),
]
