"""Custom pipeline stages and stage templates (H01, U23). One APIView per action.

GET  stages                       custom stages + open counts   applications.read | stages.manage
POST stages                       {name, candidateLabel?, position?}   stages.manage
PATCH stages/<id>                 edit (expectedUpdatedAt -> STALE_WRITE)   stages.manage
POST stages/<id>/deactivate | activate   stages.manage
GET  stage-templates              templates   jobs.view | stages.manage
POST stage-templates              {name, entries, isDefault?}   stages.manage
PATCH stage-templates/<id>        name, entries, isDefault   stages.manage
PUT  jobs/<id>/stage-template     {stageTemplateId | null}   jobs.create on the job
GET  jobs/<id>/pipeline-columns   ordered columns with counts   applications.read | panel read
"""

from __future__ import annotations

from rest_framework.response import Response

from apps.jobs.scoping import get_job_for
from apps.jobs.services.set_stage_template import set_stage_template
from apps.stages import selectors
from apps.stages.models import StageTemplate
from apps.stages.serializers import (
    JobTemplateSerializer,
    StageCreateSerializer,
    StageUpdateSerializer,
    TemplateCreateSerializer,
    TemplateUpdateSerializer,
)
from apps.stages.services import stages as stage_services
from apps.stages.services import templates as template_services
from core.errors import Forbidden
from core.permissions.drf import require_any_permission, require_permission
from core.views import CompanyAPIView

CanManage = require_permission("stages.manage")
CanListStages = require_any_permission("applications.read", "stages.manage")
CanListTemplates = require_any_permission("jobs.view", "stages.manage")
CanAssign = require_permission("jobs.create")


def _is_read(request) -> bool:
    return request.method in ("GET", "HEAD", "OPTIONS")


def _stage_response(ctx, stage, *, status: int = 200) -> Response:
    counts = selectors.open_counts(ctx.company)
    return Response(
        selectors.stage_payload(
            stage,
            open_count=counts.get(selectors.stage_key(stage), 0),
            templates=stage.templates.count(),
        ),
        status=status,
    )


def _template_response(template: StageTemplate, *, status: int = 200) -> Response:
    template = StageTemplate.objects.prefetch_related("items").get(pk=template.pk)
    return Response(selectors.template_payload(template), status=status)


class StageListCreateView(CompanyAPIView):
    def get_permissions(self):
        return [(CanListStages if _is_read(self.request) else CanManage)()]

    def get(self, request, company):
        return Response(selectors.stage_page(request.ctx, request.query_params))

    def post(self, request, company):
        data = StageCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        stage = stage_services.create_stage(request.ctx, dict(data.validated_data), request=request)
        return _stage_response(request.ctx, stage, status=201)


class StageDetailView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanManage]

    def patch(self, request, company, id):
        data = StageUpdateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = dict(data.validated_data)
        expected = values.pop("expected_updated_at", None)
        stage = stage_services.update_stage(
            request.ctx, id, values, expected_updated_at=expected, request=request
        )
        return _stage_response(request.ctx, stage)


class StageDeactivateView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanManage]

    def post(self, request, company, id):
        stage = stage_services.deactivate_stage(request.ctx, id, request=request)
        return _stage_response(request.ctx, stage)


class StageActivateView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanManage]

    def post(self, request, company, id):
        stage = stage_services.activate_stage(request.ctx, id, request=request)
        return _stage_response(request.ctx, stage)


class TemplateListCreateView(CompanyAPIView):
    def get_permissions(self):
        return [(CanListTemplates if _is_read(self.request) else CanManage)()]

    def get(self, request, company):
        return Response(selectors.template_page(request.ctx, request.query_params))

    def post(self, request, company):
        data = TemplateCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        template = template_services.create_template(
            request.ctx, dict(data.validated_data), request=request
        )
        return _template_response(template, status=201)


class TemplateDetailView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanManage]

    def patch(self, request, company, id):
        data = TemplateUpdateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = dict(data.validated_data)
        expected = values.pop("expected_updated_at", None)
        template = template_services.update_template(
            request.ctx, id, values, expected_updated_at=expected, request=request
        )
        return _template_response(template)


class JobStageTemplateView(CompanyAPIView):
    permission_classes = [*CompanyAPIView.permission_classes, CanAssign]

    def put(self, request, company, id):
        data = JobTemplateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        job = set_stage_template(
            request.ctx,
            id,
            data.validated_data["stage_template_id"],
            expected_updated_at=data.validated_data.get("expected_updated_at"),
            request=request,
        )
        return Response(
            {
                "job_id": str(job.pk),
                "stage_template_id": str(job.stage_template_id) if job.stage_template_id else None,
                "updated_at": job.updated_at,
            }
        )


class JobPipelineColumnsView(CompanyAPIView):
    """Columns of one job's pipeline with counts of what the viewer may see. Staff need
    ``applications.read`` on the job; a panel member reads it for a job they sit on."""

    def get(self, request, company, id):
        ctx = request.ctx
        try:
            job = get_job_for(ctx, id, need="applications.read")
        except Forbidden:
            job = get_job_for(ctx, id, need="applications.read_panel")
        return Response(selectors.pipeline_columns(ctx, job))
