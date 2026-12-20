"""Route specs for the forms API (U18 sweeps)."""

from __future__ import annotations

from apps.forms.engine import default_application_schema
from apps.forms.models import FormTemplate
from apps.jobs.factories import JobPostFactory
from tests.integration.route_spec import RouteSpec


def _job(company) -> dict:
    return {"job_id": str(JobPostFactory(company=company, state="draft").pk)}


def _template(company) -> dict:
    template, _ = FormTemplate.objects.get_or_create(
        company=company,
        kind="application",
        name="Route sweep",
        defaults={"schema": default_application_schema("Declaration.")},
    )
    return {"template_id": str(template.pk)}


EDIT = "forms.edit"

ROUTE_SPECS: list[RouteSpec] = [
    RouteSpec(
        "forms:rehire-standard-form",
        ("POST",),
        access="permission",
        permission="jobs.defaults.manage",
    ),
    RouteSpec("forms:draft", ("GET", "PUT"), access="permission", permission=EDIT, url_kwargs=_job),
    RouteSpec(
        "forms:draft-from-template",
        ("POST",),
        access="permission",
        permission=EDIT,
        url_kwargs=_job,
    ),
    RouteSpec("forms:publish", ("POST",), access="permission", permission=EDIT, url_kwargs=_job),
    # The template list and detail open with forms.edit or forms.templates.manage (same roles).
    RouteSpec("forms:templates", ("GET",), access="permission", permission=EDIT),
    RouteSpec(
        "forms:templates", ("POST",), access="permission", permission="forms.templates.manage"
    ),
    RouteSpec(
        "forms:template", ("GET",), access="permission", permission=EDIT, url_kwargs=_template
    ),
    # Imports: forms.edit for a form, checklists.manage for a checklist (the kind is a parameter).
    RouteSpec("forms:import-template", ("GET",), access="permission", permission=EDIT),
    RouteSpec("forms:import-parse", ("POST",), access="permission", permission=EDIT),
]
