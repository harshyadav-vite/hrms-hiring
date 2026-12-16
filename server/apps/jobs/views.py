"""Jobs API: one APIView per action (CONTRACTS section 3). Paths are under ``/api/v1/c/<company>/``.

* ``GET jobs`` list (role scope; search, filters, sort, cursor): ``jobs.view``
* ``POST jobs`` create from an approved requisition: ``jobs.create``
* ``GET jobs/export`` xlsx / csv of the filtered list: ``jobs.view``
* ``GET jobs/eligible-requisitions`` approved requisitions with free openings (F03): ``jobs.create``
* ``GET jobs/people`` active members for the pickers: ``jobs.create``
* ``GET jobs/<id>`` the ``JobDetail`` of the builder: ``jobs.view`` on the job, or a panel seat
* ``PATCH jobs/<id>`` tab 1 fields, autosave (``expectedUpdatedAt``): ``jobs.create`` on the job
* ``POST jobs/<id>/clone`` a new draft copy (F08): ``jobs.create`` on the job
* ``GET jobs/<id>/qr/png`` and ``/qr/svg`` the QR code of the public link (F14): ``jobs.view``
* ``PUT jobs/<id>/panel`` panel, score scale, rounds: ``jobs.create`` on the job
* ``PATCH jobs/<id>/settings`` default sender, visibility, one application per email, message

Every per-job view resolves the job through ``apps.jobs.scoping`` (``get_job_for`` /
``get_job_for_view``) so a panel-only user never reaches a role key, and another company's job
is 404.
"""

from __future__ import annotations

from django.http import HttpResponse
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.jobs import selectors
from apps.jobs.scoping import get_job_for
from apps.jobs.serializers import (
    ActionSerializer,
    BulkJobsSerializer,
    JobCreateSerializer,
    JobDetailsSerializer,
    JobPanelSerializer,
    JobSettingsSerializer,
    RehireDefaultsSerializer,
    changes_of,
)
from apps.jobs.services.clone_job import clone_job
from apps.jobs.services.create_job import create_job
from apps.jobs.services.qr import render_qr
from apps.jobs.services.rehire_defaults import update_rehire_defaults
from apps.jobs.services.review_actions import bulk_row, run_action
from apps.jobs.services.set_panel import set_panel, set_settings
from apps.jobs.services.update_job import update_job
from core.bulk import ASYNC_THRESHOLD, Rejected, resolve_selection, run_bulk
from core.errors import ValidationFailed
from core.exporter import ExportColumn, ListExportView
from core.filters import apply_filters
from core.pagination import paginate
from core.permissions.drf import require_permission
from core.views import CompanyAPIView

CanView = require_permission("jobs.view")
CanCreate = require_permission("jobs.create")


def detail_response(ctx, job_id, *, status: int = 200, extra: dict | None = None) -> Response:
    job = selectors.detail_queryset().get(pk=job_id)
    payload = selectors.job_detail(ctx, job)
    if extra:
        payload.update(extra)
    return Response(payload, status=status)


class JobListCreateView(CompanyAPIView):
    def get_permissions(self):
        return [(CanView if self.request.method in ("GET", "HEAD", "OPTIONS") else CanCreate)()]

    def get(self, request, company):
        qs = apply_filters(
            selectors.listed_jobs(request.ctx), request.query_params, selectors.list_filter_spec()
        )
        return Response(paginate(qs, request.query_params, to_payload=selectors.job_row))

    def post(self, request, company):
        data = JobCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        job = create_job(
            request.ctx,
            requisition_id=data.validated_data["requisition_id"],
            title=data.validated_data.get("title"),
            openings=data.validated_data.get("openings"),
            request=request,
        )
        return detail_response(request.ctx, job.pk, status=201)


class EligibleRequisitionsView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanCreate]

    def get(self, request, company):
        return Response({"results": selectors.eligible_requisitions(request.ctx)})


class RehireDefaultsView(CompanyAPIView):
    """``GET/PUT settings/rehire-defaults``: what a job made from a rehire requisition starts
    with. Needs ``jobs.defaults.manage`` (HR admin, technical admin)."""

    permission_classes = [
        *CompanyAPIView.permission_classes,
        require_permission("jobs.defaults.manage"),
    ]

    def get(self, request, company):
        return Response(selectors.rehire_defaults_payload(request.ctx))

    def put(self, request, company):
        data = RehireDefaultsSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        row = update_rehire_defaults(
            request.ctx,
            stage_template_id=v["stage_template_id"],
            form_template_id=v["form_template_id"],
            visibility=v["visibility"],
            expected_updated_at=v.get("expected_updated_at"),
            request=request,
        )
        return Response(selectors.rehire_defaults_payload(request.ctx, row))


class PeopleView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanCreate]

    def get(self, request, company):
        return Response({"results": selectors.company_people(request.ctx)})


class JobDetailView(CompanyAPIView):
    """GET needs ``jobs.view`` on the job (or a seat on its panel); PATCH needs ``jobs.create``."""

    def get_permissions(self):
        if self.request.method == "PATCH":
            return [CanCreate()]
        return [
            IsAuthenticated()
        ]  # the job-level check in get_job_for_view decides (panel members may read)

    def get(self, request, company, id):
        job = selectors.get_job_for_view(request.ctx, id)
        return Response(selectors.job_detail(request.ctx, job))

    def patch(self, request, company, id):
        data = JobDetailsSerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        job, sent_back = update_job(
            request.ctx,
            id,
            changes_of(data),
            expected_updated_at=data.validated_data.get("expected_updated_at"),
            request=request,
        )
        return detail_response(request.ctx, job.pk, extra={"sent_back_to_review": sent_back})


class JobPanelView(CompanyAPIView):
    """Tab 4: the panel (two or more active people), the score scale and the rounds."""

    permission_classes = [*CompanyAPIView.permission_classes, CanCreate]

    def put(self, request, company, id):
        get_job_for(request.ctx, id, need="jobs.create")  # 404 / 403 before the body is judged
        data = JobPanelSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        job = set_panel(
            request.ctx,
            id,
            panel_ids=v["panel_ids"],
            score_max=v["score_max"],
            rounds=v["rounds"],
            expected_updated_at=v.get("expected_updated_at"),
            request=request,
        )
        return detail_response(request.ctx, job.pk)


class JobSettingsView(CompanyAPIView):
    """Tab 6 settings: default sender, visibility, one application per email, confirmation."""

    permission_classes = [*CompanyAPIView.permission_classes, CanCreate]

    def patch(self, request, company, id):
        data = JobSettingsSerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        job = set_settings(
            request.ctx,
            id,
            changes_of(data),
            expected_updated_at=data.validated_data.get("expected_updated_at"),
            request=request,
        )
        return detail_response(request.ctx, job.pk)


class JobReviewsView(CompanyAPIView):
    """The review trail of a post (submitted, approved, sent back, published ...)."""

    def get_permissions(self):
        return [IsAuthenticated()]

    def get(self, request, company, id):
        job = selectors.get_job_for_view(request.ctx, id)
        return Response({"results": selectors.review_trail(job)})


class JobActionView(CompanyAPIView):
    """Base of the state actions: the key is checked on the job by ``run_action``."""

    action: str = ""
    permission_classes = [*CompanyAPIView.permission_classes]

    def post(self, request, company, id):
        data = ActionSerializer(data=request.data or {})
        data.is_valid(raise_exception=True)
        job = run_action(
            request.ctx,
            id,
            self.action,
            comment=data.validated_data.get("comment", ""),
            closing_date=data.validated_data.get("closing_date"),
            request=request,
        )
        return detail_response(request.ctx, job.pk)


def _action_view(name: str, action: str, key: str) -> type[JobActionView]:
    cls = type(
        name,
        (JobActionView,),
        {
            "action": action,
            "permission_classes": [*CompanyAPIView.permission_classes, require_permission(key)],
            "__doc__": f"POST jobs/<id>/{action.replace('_', '-')}: needs ``{key}`` on the job.",
        },
    )
    return cls


SubmitReviewView = _action_view("SubmitReviewView", "submit_review", "jobs.submit_review")
ApproveView = _action_view("ApproveView", "approve", "jobs.approve")
SendBackView = _action_view("SendBackView", "send_back", "jobs.approve")
PublishView = _action_view("PublishView", "publish", "jobs.publish")
PauseView = _action_view("PauseView", "pause", "jobs.publish")
ResumeView = _action_view("ResumeView", "resume", "jobs.publish")
CloseView = _action_view("CloseView", "close", "jobs.publish")
ReopenView = _action_view("ReopenView", "reopen", "jobs.publish")
ArchiveView = _action_view("ArchiveView", "archive", "jobs.publish")


class JobCloneView(CompanyAPIView):
    """POST jobs/<id>/clone (F08): a new draft with the details, panel, scoring and settings, and
    whatever the clone hooks copy. No requisition, no dates."""

    permission_classes = [*CompanyAPIView.permission_classes, CanCreate]

    def post(self, request, company, id):
        job = clone_job(request.ctx, id, request=request)
        return detail_response(request.ctx, job.pk, status=201)


class JobQrView(CompanyAPIView):
    """GET jobs/<id>/qr/png and jobs/<id>/qr/svg: the QR code of the public link (F14)."""

    fmt: str = "png"
    permission_classes = [*CompanyAPIView.permission_classes, CanView]
    content_types = {"png": "image/png", "svg": "image/svg+xml"}

    def get(self, request, company, id):
        job = get_job_for(request.ctx, id, need="jobs.view")
        try:
            scale = int(request.query_params.get("scale", 10))
        except ValueError:
            raise ValidationFailed(
                "Scale must be a whole number.", field_errors={"scale": ["Enter a whole number."]}
            ) from None
        body = render_qr(job, self.fmt, scale=scale)
        response = HttpResponse(body, content_type=self.content_types[self.fmt])
        response["Content-Disposition"] = f'attachment; filename="{job.slug}-qr.{self.fmt}"'
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "default-src 'none'; sandbox"
        response["Cache-Control"] = "private, no-store"
        return response


class JobQrPngView(JobQrView):
    fmt = "png"


class JobQrSvgView(JobQrView):
    fmt = "svg"


class BulkJobActionView(CompanyAPIView):
    """POST jobs/bulk/close and jobs/bulk/pause: ``{ids}`` or ``{filter}``; HR admin only."""

    action: str = ""
    event: str = ""
    permission_classes = [*CompanyAPIView.permission_classes, require_permission("jobs.publish")]

    def post(self, request, company):
        body = BulkJobsSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        ctx = request.ctx
        selection = resolve_selection(
            {k: body.validated_data[k] for k in ("ids", "filter") if k in body.validated_data},
            queryset=selectors.listed_jobs(ctx),
            spec=selectors.list_filter_spec(),
        )
        if len([s for s in selection if not isinstance(s, Rejected)]) > ASYNC_THRESHOLD:
            raise ValidationFailed(
                f"Select at most {ASYNC_THRESHOLD} job posts at a time.", code="TOO_MANY_ROWS"
            )
        action = self.action

        def row(job_id, row_ctx):
            bulk_row(job_id, row_ctx, action=action, request=request)

        return Response(run_bulk(selection, row, ctx, self.event, request=request))


class BulkCloseView(BulkJobActionView):
    action, event = "close", "jobs.job.bulk_closed"


class BulkPauseView(BulkJobActionView):
    action, event = "pause", "jobs.job.bulk_paused"


class JobsExport(ListExportView):
    permission = "jobs.view"
    screen = "Jobs"
    filter_spec = selectors.list_filter_spec()
    # Keys are the grid's column keys (the DataTable sends the visible ones as ``columns=``).
    columns = [
        ExportColumn("title", "Title"),
        ExportColumn("state", "State"),
        ExportColumn("department", "Department"),
        ExportColumn("location", "Locations"),
        ExportColumn("openings", "Openings", "number"),
        ExportColumn("hiredCount", "Hired", "number"),
        ExportColumn("hiringManager", "Hiring manager"),
        ExportColumn("closing", "Closing date", "date"),
        ExportColumn("applicationsCount", "Applications", "number"),
        ExportColumn("updatedAt", "Last updated", "datetime"),
    ]

    def get_queryset(self, ctx):
        return selectors.listed_jobs(ctx)

    def row(self, obj, ctx) -> dict:
        row = selectors.job_row(obj)
        return {
            "title": row["title"],
            "state": obj.get_state_display(),
            "department": row["department_name"],
            "location": ", ".join(row["locations"]),
            "openings": row["openings"],
            "hiredCount": row["hired_count"],
            "hiringManager": row["hiring_manager_name"] or "",
            "closing": row["closing_date"],
            "applicationsCount": row["applications_count"],
            "updatedAt": row["updated_at"],
        }
