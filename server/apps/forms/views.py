"""Forms API: one APIView per action (CONTRACTS section 3). Company scope, no public endpoints.

GET  jobs/<id>/form/draft                  the draft (created on first open)        forms.edit
PUT  jobs/<id>/form/draft                  save {schema, expectedUpdatedAt}         forms.edit
POST jobs/<id>/form/publish                publish the draft as the next version    forms.edit
POST jobs/<id>/form/draft/from-template    {templateId}                             forms.edit
GET  form-templates                        list                     forms.edit | templates.manage
POST form-templates                        {name, schema}           forms.templates.manage
GET  form-templates/<id>                   one template + schema    forms.edit | templates.manage
GET  form-imports/template?kind=           Excel sheet to fill in   forms.edit | checklists.manage
POST form-imports/parse                    multipart file + kind    forms.edit | checklists.manage
"""

from __future__ import annotations

from django.http import HttpResponse
from rest_framework.response import Response

from apps.forms import form_import, rehire, selectors, services
from apps.forms.limits import BodyCapMixin
from apps.forms.serializers import (
    DraftInputSerializer,
    FromTemplateInputSerializer,
    ImportKindSerializer,
    TemplateInputSerializer,
)
from apps.jobs import selectors as job_selectors
from apps.jobs.scoping import get_job_for
from core.errors import Forbidden, NotFound, ValidationFailed
from core.permissions.drf import require_any_permission, require_permission
from core.ratelimit import throttle
from core.views import CompanyAPIView

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class _JobFormView(BodyCapMixin, CompanyAPIView):
    permission_classes = [require_permission("forms.edit")]

    def job(self, request, job_id):
        return get_job_for(request.ctx, job_id, need="forms.edit")


class FormDraftView(_JobFormView):
    def get(self, request, company, job_id):
        job = self.job(request, job_id)
        form = services.ensure_form(request.ctx, job, request=request)
        return Response(services.draft_payload(request.ctx, job, form))

    def put(self, request, company, job_id):
        job = self.job(request, job_id)
        data = DraftInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return Response(
            services.save_draft(
                request.ctx,
                job,
                data.validated_data["schema"],
                expected_updated_at=data.validated_data.get("expected_updated_at"),
                request=request,
            )
        )


class FormPublishView(_JobFormView):
    def post(self, request, company, job_id):
        job = self.job(request, job_id)
        return Response(services.publish_form(request.ctx, job, request=request), status=201)


class FormFromTemplateView(_JobFormView):
    def post(self, request, company, job_id):
        job = self.job(request, job_id)
        data = FromTemplateInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return Response(
            services.start_from_template(
                request.ctx,
                job,
                data.validated_data["template_id"],
                expected_updated_at=data.validated_data.get("expected_updated_at"),
                request=request,
            )
        )


class FormTemplateListCreateView(BodyCapMixin, CompanyAPIView):
    def get_permissions(self):
        if self.request.method == "POST":
            return [require_permission("forms.templates.manage")()]
        return [require_any_permission("forms.edit", "forms.templates.manage")()]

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
        return Response(services.template_payload(template), status=201)


class FormTemplateDetailView(CompanyAPIView):
    permission_classes = [require_any_permission("forms.edit", "forms.templates.manage")]

    def get(self, request, company, template_id):
        template = selectors.get_template(request.ctx.company, template_id)
        if template is None:
            raise NotFound("We could not find that template.")
        return Response(services.template_payload(template, with_schema=True, ctx=request.ctx))


class _ImportView(BodyCapMixin, CompanyAPIView):
    """The same sheet format builds forms and checklists: ``kind`` picks the key that is needed."""

    permission_classes = [require_any_permission("forms.edit", "checklists.manage")]
    max_body_bytes = form_import.MAX_FILE_BYTES + 100_000  # the file plus multipart framing

    def kind(self, request) -> str:
        source = request.data if request.method == "POST" else request.query_params
        data = ImportKindSerializer(data=source)
        data.is_valid(raise_exception=True)
        kind = data.validated_data["kind"]
        if not request.ctx.has("checklists.manage" if kind == "checklist" else "forms.edit"):
            raise Forbidden("You do not have permission to do this.")
        return kind


class FormImportTemplateView(_ImportView):
    def get(self, request, company):
        kind = self.kind(request)
        response = HttpResponse(form_import.build_template(kind), content_type=XLSX)
        name = "checklist-items" if kind == "checklist" else "form-questions"
        response["Content-Disposition"] = f'attachment; filename="{name}-template.xlsx"'
        response["Cache-Control"] = "private, no-store"
        return response


class FormImportParseView(_ImportView):
    throttle_classes = [throttle("form-import-parse", "10/m")]

    def post(self, request, company):
        kind = self.kind(request)
        upload = request.FILES.get("file")
        if upload is None:
            raise ValidationFailed(
                "Choose a file to upload.", field_errors={"file": ["Choose a file."]}
            )
        if upload.size > form_import.MAX_FILE_BYTES:
            raise ValidationFailed("That file is larger than 5 MB.", code="FILE_TOO_LARGE")
        return Response(form_import.parse_questions(upload.name, upload.read(), kind))


class RehireStandardFormView(CompanyAPIView):
    """``POST settings/rehire-defaults/standard-form``: make the short rehire form template (once)
    and select it as the rehire default. Needs ``jobs.defaults.manage``."""

    permission_classes = [
        *CompanyAPIView.permission_classes,
        require_permission("jobs.defaults.manage"),
    ]

    def post(self, request, company):
        row, created = rehire.create_standard_form(request.ctx, request=request)
        return Response(
            job_selectors.rehire_defaults_payload(request.ctx, row), status=201 if created else 200
        )
