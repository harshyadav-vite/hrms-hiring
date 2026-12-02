"""Route specs for the document checklist API (U18 sweeps)."""

from __future__ import annotations

from apps.documents.factories import checklist_schema
from apps.documents.models import ChecklistTemplate
from apps.jobs.factories import JobPostFactory
from tests.integration.route_spec import RouteSpec


def _job(company) -> dict:
    return {"job_id": str(JobPostFactory(company=company, state="draft").pk)}


def _template(company) -> dict:
    template, _ = ChecklistTemplate.objects.get_or_create(
        company=company, name="Route sweep", defaults={"schema": checklist_schema()}
    )
    return {"template_id": str(template.pk)}


MANAGE = "checklists.manage"

ROUTE_SPECS: list[RouteSpec] = [
    RouteSpec(
        "documents:job-checklist",
        ("GET", "PUT"),
        access="permission",
        permission=MANAGE,
        url_kwargs=_job,
    ),
    RouteSpec(
        "documents:checklist-templates", ("GET", "POST"), access="permission", permission=MANAGE
    ),
    RouteSpec(
        "documents:checklist-template",
        ("GET", "PATCH", "DELETE"),
        access="permission",
        permission=MANAGE,
        url_kwargs=_template,
    ),
]
