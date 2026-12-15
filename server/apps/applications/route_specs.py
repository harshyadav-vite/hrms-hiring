"""Route specs for the pipeline API (U18 sweeps).

Panel members hold panel keys per job, never company-wide: the read endpoints answer 403 to anyone
without the key or a panel seat, and rows are then scoped by ``visible_applications``. The unmask
endpoint is exempt from the idempotency store because it returns decrypted answers.
"""

from __future__ import annotations

from apps.applications.factories import ApplicationFactory, ApplicationTagFactory, TagFactory
from apps.applications.models import Application, Tag
from apps.jobs.factories import JobPostFactory
from tests.integration.route_spec import RouteSpec

READ = "applications.read"
MANAGE_TAGS = "applications.tags.manage"


def _application(company) -> Application:
    found = Application.objects.filter(company=company).order_by("created_at").first()
    if found is not None:
        return found
    return ApplicationFactory(job_post=JobPostFactory(company=company, state="published"))


def by_id(company) -> dict:
    return {"id": str(_application(company).pk)}


def history_kwargs(company) -> dict:
    return {**by_id(company), "subject_type": "application"}


def tag_kwargs(company) -> dict:
    application = _application(company)
    link = application.application_tags.select_related("tag").first()
    if link is None:
        link = ApplicationTagFactory(application=application, tag__company=company)
    return {"id": str(application.pk), "tag_id": str(link.tag_id)}


def admin_tag_kwargs(company) -> dict:
    tag = Tag.objects.filter(company=company).order_by("created_at").first()
    return {"id": str((tag or TagFactory(company=company)).pk)}


def job_kwargs(company) -> dict:
    return {"job_id": str(_application(company).job_post_id)}


def _spec(name: str, methods: tuple[str, ...], permission: str, **kw) -> RouteSpec:
    return RouteSpec(
        f"applications:{name}", methods, access="permission", permission=permission, **kw
    )


ROUTE_SPECS = [
    _spec("applications", ("GET",), READ),
    _spec("applications-export", ("GET",), "applications.export"),
    _spec("applications-job-options", ("GET",), READ),
    _spec("applications-stage-options", ("GET",), READ),
    _spec("applications-stage-counts", ("GET",), READ, url_kwargs=job_kwargs),
    _spec("applications-board", ("GET",), READ, url_kwargs=job_kwargs),
    _spec("applications-bulk-move", ("POST",), "applications.move"),
    _spec("applications-bulk-reject", ("POST",), "applications.reject"),
    _spec("applications-bulk-tag", ("POST",), "applications.tags"),
    _spec("application", ("GET",), READ, url_kwargs=by_id, object_scoped=True),
    _spec("application-answers", ("GET",), READ, url_kwargs=by_id, object_scoped=True),
    _spec("application-other-applications", ("GET",), READ, url_kwargs=by_id, object_scoped=True),
    _spec(
        "application-unmask-compensation",
        ("POST",),
        "applications.compensation.view",
        url_kwargs=by_id,
        object_scoped=True,
        body={"reason": "u16 probe reason"},
        note="Returns decrypted salary answers: exempt from the idempotency store, no-store.",
    ),
    _spec(
        "application-move",
        ("POST",),
        "applications.move",
        url_kwargs=by_id,
        object_scoped=True,
        body={"toStage": "screening"},
    ),
    _spec(
        "application-reject", ("POST",), "applications.reject", url_kwargs=by_id, object_scoped=True
    ),
    _spec(
        "application-restore",
        ("POST",),
        "applications.restore",
        url_kwargs=by_id,
        object_scoped=True,
        body={"reason": "u16 probe"},
    ),
    _spec(
        "application-notes",
        ("GET", "POST"),
        "applications.notes",
        url_kwargs=by_id,
        object_scoped=True,
        body={"body": "u16 probe"},
    ),
    _spec(
        "application-tags",
        ("POST",),
        "applications.tags",
        url_kwargs=by_id,
        object_scoped=True,
        body={"name": "u16"},
    ),
    _spec(
        "application-tag",
        ("DELETE",),
        "applications.tags",
        url_kwargs=tag_kwargs,
        object_scoped=True,
    ),
    _spec("tags", ("GET",), READ),
    _spec("tags-admin", ("GET",), MANAGE_TAGS),
    _spec(
        "tag-detail",
        ("PATCH",),
        MANAGE_TAGS,
        url_kwargs=admin_tag_kwargs,
        object_scoped=True,
        body={"name": "u56 probe"},
    ),
    _spec(
        "tag-merge",
        ("POST",),
        MANAGE_TAGS,
        url_kwargs=admin_tag_kwargs,
        object_scoped=True,
        body={"targetId": "00000000-0000-4000-8000-000000000000"},
    ),
    _spec(
        "tag-deactivate",
        ("POST",),
        MANAGE_TAGS,
        url_kwargs=admin_tag_kwargs,
        object_scoped=True,
        body={"reason": "u56 probe"},
    ),
    _spec("tag-activate", ("POST",), MANAGE_TAGS, url_kwargs=admin_tag_kwargs, object_scoped=True),
    _spec("history", ("GET",), READ, url_kwargs=history_kwargs, object_scoped=True),
]
