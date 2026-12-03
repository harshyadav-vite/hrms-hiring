"""Route specs for the document checklist API (U18 sweeps)."""

from __future__ import annotations

from apps.applications.models import Application
from apps.documents.factories import (
    DocumentRequestFactory,
    DocumentSubmissionFactory,
    checklist_schema,
)
from apps.documents.models import ChecklistTemplate, DocumentRequest, DocumentSubmission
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


def _application(company) -> Application:
    found = Application.objects.filter(company=company).order_by("created_at").first()
    if found is not None:
        return found
    from apps.applications.factories import ApplicationFactory

    return ApplicationFactory(job_post=JobPostFactory(company=company, state="published"))


def _application_kwargs(company) -> dict:
    return {"id": str(_application(company).pk)}


def _request(company) -> DocumentRequest:
    found = DocumentRequest.objects.filter(application__company=company).first()
    if found is not None:
        return found
    application = _application(company)
    return DocumentRequestFactory(
        application=application,
        requested_by=application.job_post.hiring_manager or application.job_post.created_by,
    )


def _request_kwargs(company) -> dict:
    return {"id": str(_request(company).pk)}


def _submission_kwargs(company) -> dict:
    request = _request(company)
    sub = DocumentSubmission.objects.filter(request=request).first()
    if sub is None:
        sub = DocumentSubmissionFactory(request=request)
    return {"id": str(sub.pk)}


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
    RouteSpec(
        "documents:eligibility",
        ("GET",),
        access="permission",
        permission="documents.request",
        url_kwargs=_application_kwargs,
        object_scoped=True,
    ),
    RouteSpec(
        "documents:request-create",
        ("POST",),
        access="permission",
        permission="documents.request",
        url_kwargs=_application_kwargs,
        object_scoped=True,
    ),
    RouteSpec(
        "documents:request-bulk", ("POST",), access="permission", permission="documents.request"
    ),
    RouteSpec(
        "documents:request-current",
        ("GET",),
        access="permission",
        permission="documents.view",
        url_kwargs=_application_kwargs,
        object_scoped=True,
        note="Panel members read it for jobs they sit on (panel-also key).",
    ),
    RouteSpec(
        "documents:item-verify",
        ("POST",),
        access="permission",
        permission="documents.verify",
        url_kwargs=_submission_kwargs,
        object_scoped=True,
    ),
    RouteSpec(
        "documents:item-send-back",
        ("POST",),
        access="permission",
        permission="documents.verify",
        url_kwargs=_submission_kwargs,
        object_scoped=True,
        body={"reason": "u22 probe"},
    ),
    RouteSpec(
        "documents:request-return",
        ("POST",),
        access="permission",
        permission="documents.verify",
        url_kwargs=_request_kwargs,
        object_scoped=True,
    ),
    RouteSpec(
        "documents:request-cancel",
        ("POST",),
        access="permission",
        permission="documents.cancel",
        url_kwargs=_request_kwargs,
        object_scoped=True,
        body={"reason": "u22 probe"},
    ),
]
