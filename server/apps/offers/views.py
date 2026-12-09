"""Offer template API, staff only (CONTRACTS section 3, UNITS U14).

GET   offer-templates                       latest version of each template (?versions=all: every
                                            version; search, sort, cursor)    manage or offers.view
POST  offer-templates                       upload a .docx (multipart: file, name?)  manage
GET   offer-templates/fields                the merge fields and what they mean
GET   offer-templates/<id>                  one template with its versions    manage or offers.view
POST  offer-templates/<id>/check            re-run the safety, field and salary checks   manage
POST  offer-templates/<id>/preview          sample letter as a PDF document   manage
GET   jobs/<id>/offer-template              the job's choice                offers.view on the job
PUT   jobs/<id>/offer-template              {templateId | null}                manage on the job

``manage`` is ``offer_templates.manage`` (HR admin, hiring manager). A job outside the caller's
scope is a 404; a template of another company is a 404.
"""

from __future__ import annotations

from rest_framework import serializers
from rest_framework.response import Response

from apps.jobs.scoping import get_job_for
from apps.offers import selectors, services
from core.filters import apply_filters
from core.pagination import paginate
from core.permissions.drf import require_any_permission, require_permission
from core.views import CompanyAPIView

CanManage = require_permission("offer_templates.manage")
CanView = require_permission("offers.view")
CanRead = require_any_permission("offer_templates.manage", "offers.view")


class UploadInputSerializer(serializers.Serializer):
    name = serializers.CharField(required=False, allow_blank=True, max_length=1000)


class JobTemplateInputSerializer(serializers.Serializer):
    template_id = serializers.CharField(
        required=False, allow_null=True, allow_blank=True, max_length=64
    )


class TemplateListCreateView(CompanyAPIView):
    def get_permissions(self):
        return [(CanRead if self.request.method == "GET" else CanManage)()]

    def get(self, request, company):
        all_versions = request.query_params.get("versions") == "all"
        qs = apply_filters(
            selectors.templates_for(request.ctx.company, all_versions=all_versions),
            request.query_params,
            selectors.FILTER_SPEC,
        )
        return Response(paginate(qs, request.query_params, to_payload=selectors.template_payload))

    def post(self, request, company):
        body = UploadInputSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        template = services.upload_template(
            ctx=request.ctx,
            name=body.validated_data.get("name", ""),
            upload=request.FILES.get("file"),
            request=request,
        )
        return Response(selectors.template_payload(template, with_versions=True), status=201)


class TemplateFieldsView(CompanyAPIView):
    permission_classes = [CanRead]

    def get(self, request, company):
        return Response({"fields": selectors.fields_help()})


class TemplateDetailView(CompanyAPIView):
    permission_classes = [CanRead]

    def get(self, request, company, id):
        template = services.get_template(request.ctx, id)
        return Response(selectors.template_payload(template, with_versions=True))


class TemplateCheckView(CompanyAPIView):
    permission_classes = [CanManage]

    def post(self, request, company, id):
        template, result = services.check_template(ctx=request.ctx, template_id=id, request=request)
        return Response(
            {
                "template": selectors.template_payload(template, with_versions=True),
                "passed": result.passed,
                "unsafe": result.unsafe or None,
                "unknownFields": result.unknown_fields,
                "lines": result.salary_lines,
                "fields": sorted(result.fields),
            }
        )


class TemplatePreviewView(CompanyAPIView):
    permission_classes = [CanManage]
    # LibreOffice runs under the advisory lock; the service stores the PDF in a short transaction.
    atomic_writes = False

    def post(self, request, company, id):
        template, document, pages = services.preview_template(
            ctx=request.ctx, template_id=id, request=request
        )
        return Response(
            {
                "templateId": str(template.pk),
                "documentId": str(document.pk),
                "fileName": document.original_filename,
                "pageCount": pages,
            },
            status=201,
        )


class JobOfferTemplateView(CompanyAPIView):
    def get_permissions(self):
        # The key is checked first (403); the job is then resolved in the caller's scope (404).
        return [(CanView if self.request.method == "GET" else CanManage)()]

    def get(self, request, company, job_id):
        job = get_job_for(request.ctx, job_id, need="offers.view")
        return Response(selectors.job_template_payload(job))

    def put(self, request, company, job_id):
        job = get_job_for(request.ctx, job_id, need="offer_templates.manage")
        body = JobTemplateInputSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        services.set_job_template(
            ctx=request.ctx,
            job=job,
            template_id=body.validated_data.get("template_id"),
            request=request,
        )
        return Response(selectors.job_template_payload(job))
