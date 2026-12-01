"""Jobs API: one APIView per action (CONTRACTS section 3). Paths are under ``/api/v1/c/<company>/``.

* ``GET jobs`` list (role scope; search, filters, sort, cursor): ``jobs.view``
* ``POST jobs`` create from an approved requisition: ``jobs.create``
* ``GET jobs/export`` xlsx / csv of the filtered list: ``jobs.view``
* ``GET jobs/eligible-requisitions`` approved requisitions with free openings (F03): ``jobs.create``
* ``GET jobs/people`` active members for the pickers: ``jobs.create``
* ``GET jobs/<id>`` the ``JobDetail`` of the builder: ``jobs.view`` on the job, or a panel seat
* ``PATCH jobs/<id>`` tab 1 fields, autosave (``expectedUpdatedAt``): ``jobs.create`` on the job
* ``PUT jobs/<id>/panel`` panel, score scale, rounds: ``jobs.create`` on the job
* ``PATCH jobs/<id>/settings`` default sender, visibility, one application per email, message

Every per-job view resolves the job through ``apps.jobs.scoping`` (``get_job_for`` /
``get_job_for_view``) so a panel-only user never reaches a role key, and another company's job
is 404.
"""

from __future__ import annotations

from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.jobs import selectors
from apps.jobs.serializers import (
    JobCreateSerializer,
    JobDetailsSerializer,
    JobPanelSerializer,
    JobSettingsSerializer,
    changes_of,
)
from apps.jobs.services.create_job import create_job
from apps.jobs.services.set_panel import set_panel, set_settings
from apps.jobs.services.update_job import update_job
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


class JobsExport(ListExportView):
    permission = "jobs.view"
    screen = "Jobs"
    filter_spec = selectors.list_filter_spec()
    columns = [
        ExportColumn("title", "Title"),
        ExportColumn("department", "Department"),
        ExportColumn("locations", "Locations"),
        ExportColumn("state", "State"),
        ExportColumn("openings", "Openings", "number"),
        ExportColumn("hired", "Hired", "number"),
        ExportColumn("hiringManager", "Hiring manager"),
        ExportColumn("closingAt", "Closing date", "date"),
        ExportColumn("applications", "Applications", "number"),
        ExportColumn("updatedAt", "Last updated", "datetime"),
    ]

    def get_queryset(self, ctx):
        return selectors.listed_jobs(ctx)

    def row(self, obj, ctx) -> dict:
        row = selectors.job_row(obj)
        return {
            "title": row["title"],
            "department": row["department_name"],
            "locations": ", ".join(row["locations"]),
            "state": obj.get_state_display(),
            "openings": row["openings"],
            "hired": row["hired_count"],
            "hiringManager": row["hiring_manager_name"] or "",
            "closingAt": row["closing_date"],
            "applications": row["applications_count"],
            "updatedAt": row["updated_at"],
        }
