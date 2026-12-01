"""Admin (technical admin) endpoints: system health, job runs, failed jobs, backups, event log.

All are global (no company in the path) and gated by a global permission key. A member of a company
who is not the technical admin always gets 403.
"""

from __future__ import annotations

from rest_framework import serializers
from rest_framework.response import Response

from apps.ops import selectors
from apps.ops.services.failed_jobs import resolve_failed_job, retry_failed_job
from core.filters import DateRangeFilter, EnumFilter, FilterSpec, TextFilter, apply_filters
from core.models import FailedJob, JobRun
from core.pagination import paginate
from core.permissions.drf import require_global_permission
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
            from django.db.models import Q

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
