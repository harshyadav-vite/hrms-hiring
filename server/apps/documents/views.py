"""Document checklist API (checklist part of the documents app; requests are U22).

Every endpoint needs ``checklists.manage``.

GET    jobs/<id>/document-checklist    the job's checklist (an empty schema when none)
PUT    jobs/<id>/document-checklist    save {schema, expectedUpdatedAt}
GET    checklist-templates             list
POST   checklist-templates             {name, schema}
GET    checklist-templates/<id>        one template with its schema
PATCH  checklist-templates/<id>        {name?, schema?, expectedUpdatedAt?}
DELETE checklist-templates/<id>
"""

from __future__ import annotations

from rest_framework.response import Response

from apps.documents import selectors, services
from apps.documents.serializers import (
    ChecklistInputSerializer,
    TemplateInputSerializer,
    TemplateUpdateSerializer,
)
from apps.forms.limits import BodyCapMixin
from apps.jobs.scoping import get_job_for
from core.errors import NotFound
from core.permissions.drf import require_permission
from core.views import CompanyAPIView


class _ChecklistView(BodyCapMixin, CompanyAPIView):
    permission_classes = [require_permission("checklists.manage")]


class JobChecklistView(_ChecklistView):
    def job(self, request, job_id):
        return get_job_for(request.ctx, job_id, need="checklists.manage")

    def get(self, request, company, job_id):
        job = self.job(request, job_id)
        return Response(services.checklist_payload(job, selectors.job_checklist(job)))

    def put(self, request, company, job_id):
        job = self.job(request, job_id)
        data = ChecklistInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return Response(
            services.save_checklist(
                request.ctx,
                job,
                data.validated_data["schema"],
                **(
                    {"expected_updated_at": data.validated_data["expected_updated_at"]}
                    if "expected_updated_at" in data.validated_data
                    else {}
                ),
                request=request,
            )
        )


class ChecklistTemplateListCreateView(_ChecklistView):
    def get(self, request, company):
        results = [
            services.template_payload(t) for t in selectors.templates_for(request.ctx.company)
        ]
        return Response(
            {"results": results, "next_cursor": None, "prev_cursor": None, "count": len(results)}
        )

    def post(self, request, company):
        data = TemplateInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        template = services.create_template(
            request.ctx,
            name=data.validated_data["name"],
            schema=data.validated_data["schema"],
            request=request,
        )
        return Response(services.template_payload(template, with_schema=True), status=201)


class ChecklistTemplateDetailView(_ChecklistView):
    def get(self, request, company, template_id):
        template = selectors.get_template(request.ctx.company, template_id)
        if template is None:
            raise NotFound("We could not find that template.")
        return Response(services.template_payload(template, with_schema=True))

    def patch(self, request, company, template_id):
        data = TemplateUpdateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data
        template = services.update_template(
            request.ctx,
            template_id,
            name=values.get("name"),
            schema=values.get("schema"),
            expected_updated_at=values.get("expected_updated_at"),
            request=request,
        )
        return Response(services.template_payload(template, with_schema=True))

    def delete(self, request, company, template_id):
        services.delete_template(request.ctx, template_id, request=request)
        return Response(status=204)
