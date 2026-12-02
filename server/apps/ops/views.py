"""Admin (technical admin) endpoints: system health, job runs, failed jobs, backups, event log.

All are global (no company in the path) and gated by a global permission key. A member of a company
who is not the technical admin always gets 403.
"""

from __future__ import annotations

from dataclasses import dataclass

from django.db.models import Q
from django.http import HttpResponse
from rest_framework import serializers
from rest_framework.response import Response

from apps.ops import selectors
from apps.ops.services.failed_jobs import resolve_failed_job, retry_failed_job
from core.errors import ValidationFailed
from core.events import describe, record_event
from core.exporter import (
    CSV,
    XLSX,
    ExportColumn,
    build_csv,
    build_xlsx,
    export_filename,
    safe_filters,
)
from core.filters import (
    BoolFilter,
    DateRangeFilter,
    EnumFilter,
    Filter,
    FilterSpec,
    RelationFilter,
    TextFilter,
    apply_filters,
)
from core.models import Event, FailedJob, JobRun
from core.pagination import paginate
from core.permissions.drf import require_global_permission
from core.ratelimit import throttle
from core.views import GlobalAPIView

HEALTH = [require_global_permission("system.health.view")]


class HealthView(GlobalAPIView):
    permission_classes = HEALTH

    def get(self, request):
        response = Response(selectors.health_snapshot())
        response["Cache-Control"] = "no-store"
        return response


JOB_RUN_SPEC = FilterSpec(
    fields={
        "name": TextFilter("name"),
        "state": EnumFilter("state", choices=("running", "ok", "failed")),
        "started": DateRangeFilter("started_at"),
    },
    search=["name", "error"],
    sort={"name": "name", "state": "state", "started": "started_at", "finished": "finished_at"},
    default_sort="-started_at",
)


class JobRunListView(GlobalAPIView):
    permission_classes = HEALTH

    def get(self, request):
        qs = apply_filters(JobRun.objects.all(), request.query_params, JOB_RUN_SPEC)
        return Response(paginate(qs, request.query_params, to_payload=selectors.job_run_payload))


FAILED_JOB_SPEC = FilterSpec(
    fields={"task": TextFilter("task_name"), "failed": DateRangeFilter("failed_at")},
    search=["task_name", "error"],
    sort={"task": "task_name", "failed": "failed_at", "retried": "retried_at"},
    default_sort="-failed_at",
)
FAILED_STATES = ("open", "retried", "resolved")


class FailedJobListView(GlobalAPIView):
    permission_classes = HEALTH

    def get(self, request):
        qs = FailedJob.objects.all()
        wanted = [s for s in (request.query_params.get("status") or "").split(",") if s]
        if wanted:
            parts = Q(pk__in=[])
            if "open" in wanted:
                parts |= Q(resolved_at__isnull=True, retried_at__isnull=True)
            if "retried" in wanted:
                parts |= Q(resolved_at__isnull=True, retried_at__isnull=False)
            if "resolved" in wanted:
                parts |= Q(resolved_at__isnull=False)
            qs = qs.filter(parts)
        qs = apply_filters(qs, request.query_params, FAILED_JOB_SPEC)
        return Response(
            paginate(qs, request.query_params, to_payload=selectors.failed_job_payload)
        )


class FailedJobRetryView(GlobalAPIView):
    permission_classes = HEALTH

    def post(self, request, id):
        job = retry_failed_job(id, actor=request.user, request=request)
        return Response(selectors.failed_job_payload(job))


class ResolveInput(serializers.Serializer):
    reason = serializers.CharField(min_length=5, max_length=500, trim_whitespace=True)


class FailedJobResolveView(GlobalAPIView):
    permission_classes = HEALTH

    def post(self, request, id):
        data = ResolveInput(data=request.data)
        data.is_valid(raise_exception=True)
        job = resolve_failed_job(
            id, actor=request.user, reason=data.validated_data["reason"], request=request
        )
        return Response(selectors.failed_job_payload(job))


class BackupListView(GlobalAPIView):
    permission_classes = HEALTH

    def get(self, request):
        files = selectors.list_backup_files()
        return Response({"results": files, "count": len(files)})


# --- event log ---

EVENTS = [require_global_permission("events.view")]
EXPORT_ROW_CAP = 50_000


@dataclass
class PrefixFilter(Filter):
    """``eventType=requisitions.,jobs.job.`` matches events whose type starts with any value."""

    def apply(self, qs, name, params):
        values = [v.strip() for v in (params.get(name) or "").split(",") if v.strip()][:20]
        if not values:
            return qs
        condition = Q()
        for value in values:
            condition |= Q(**{f"{self.path}__startswith": value[:120]})
        return qs.filter(condition)


EVENT_SPEC = FilterSpec(
    fields={
        "company": RelationFilter("company_id"),
        "companySlug": EnumFilter("company__slug"),
        "actor": RelationFilter("actor_id"),
        "eventType": PrefixFilter("event_type"),
        "subjectType": EnumFilter("subject_type"),
        "subjectId": RelationFilter("subject_id"),
        "source": EnumFilter("source"),
        "privileged": BoolFilter("is_privileged"),
        "occurred": DateRangeFilter("occurred_at"),
    },
    search=["actor_label", "event_type", "subject_type"],
    sort={"occurred": "occurred_at", "eventType": "event_type", "actor": "actor_label"},
    default_sort="-occurred_at",
)


def event_queryset():
    return Event.objects.select_related("company")


class EventListView(GlobalAPIView):
    permission_classes = EVENTS

    def get(self, request):
        qs = apply_filters(event_queryset(), request.query_params, EVENT_SPEC)
        return Response(paginate(qs, request.query_params, to_payload=selectors.event_payload))


EVENT_COLUMNS = [
    ExportColumn("occurred_at", "When (IST)", "datetime"),
    ExportColumn("company_code", "Company"),
    ExportColumn("actor_label", "Who"),
    ExportColumn("event_type", "Event"),
    ExportColumn("summary", "What happened"),
    ExportColumn("subject_type", "Subject type"),
    ExportColumn("subject_id", "Subject id"),
    ExportColumn("source", "Source"),
    ExportColumn("is_privileged", "Technical admin"),
    ExportColumn("ip", "IP"),
    ExportColumn("request_id", "Request id"),
    ExportColumn("payload", "Details (redacted)"),
]


class EventExportView(GlobalAPIView):
    """``GET /admin/events/export?format=xlsx|csv&<the list's filters>``: redacted payloads only."""

    permission_classes = EVENTS
    throttle_classes = [throttle("export", "20/m")]

    def get(self, request):
        params = request.query_params
        fmt = (params.get("format") or "xlsx").lower()
        if fmt not in {"xlsx", "csv"}:
            raise ValidationFailed(
                "Choose xlsx or csv.", field_errors={"format": ["Use xlsx or csv."]}
            )
        qs = apply_filters(event_queryset(), params, EVENT_SPEC)
        total = qs.order_by().count()
        if total > EXPORT_ROW_CAP:
            raise ValidationFailed(
                f"That is {total:,} events; the limit is {EXPORT_ROW_CAP:,}. "
                "Narrow the date range.",
                code="TOO_MANY_ROWS",
            )
        rows = []
        for event in qs.iterator(chunk_size=500):
            row = selectors.event_payload(event)
            row["payload"] = row.pop("payload_json")[:4000]
            row["summary"] = describe(event)
            rows.append(row)
        record_event(
            event_type="export.downloaded",
            actor=request.user,
            request=request,
            payload={
                "screen": "Event log",
                "filters": safe_filters(params),
                "row_count": len(rows),
                "format": fmt,
            },
        )
        data = (
            build_xlsx(rows, EVENT_COLUMNS, "Event log")
            if fmt == "xlsx"
            else build_csv(rows, EVENT_COLUMNS)
        )
        response = HttpResponse(data, content_type=XLSX if fmt == "xlsx" else CSV)
        filename = export_filename("Event log", "ALL", fmt)
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response

