"""Email template API (J01), all needing ``email_templates.manage``.

GET  email-templates                        the ten candidate types with their active version
GET  email-templates/<type>                 active text, merge fields, version list
PUT  email-templates/<type>                 {subject, bodyHtml, expectedVersion?} -> new version
POST email-templates/<type>/preview         {subject?, bodyHtml?} -> rendered with sample values
POST email-templates/<type>/test-send       {senderId?} -> sends the saved version to the user
"""

from __future__ import annotations

from rest_framework import serializers
from rest_framework.response import Response

from apps.messaging import selectors
from apps.messaging.services import templates as services
from core.permissions.drf import require_permission
from core.views import CompanyAPIView

CanManage = require_permission("email_templates.manage")


class SaveInputSerializer(serializers.Serializer):
    subject = serializers.CharField(allow_blank=True, trim_whitespace=False, max_length=2000)
    body_html = serializers.CharField(allow_blank=True, trim_whitespace=False, max_length=200_000)
    expected_version = serializers.IntegerField(required=False, allow_null=True, min_value=0)


class PreviewInputSerializer(serializers.Serializer):
    subject = serializers.CharField(
        required=False, allow_blank=True, trim_whitespace=False, max_length=2000
    )
    body_html = serializers.CharField(
        required=False, allow_blank=True, trim_whitespace=False, max_length=200_000
    )


class TestSendInputSerializer(serializers.Serializer):
    sender_id = serializers.UUIDField(required=False, allow_null=True)


class TemplateView(CompanyAPIView):
    permission_classes = [CanManage]


class TemplateListView(TemplateView):
    def get(self, request, company):
        return Response({"results": selectors.list_templates(request.ctx.company)})


class TemplateDetailView(TemplateView):
    def get(self, request, company, email_type):
        return Response(selectors.get_template(request.ctx.company, email_type))

    def put(self, request, company, email_type):
        data = SaveInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        _, created = services.save_template(
            request.ctx,
            email_type,
            subject=data.validated_data["subject"],
            body_html=data.validated_data["body_html"],
            expected_version=data.validated_data.get("expected_version"),
            request=request,
        )
        body = selectors.get_template(request.ctx.company, email_type)
        return Response({**body, "created": created}, status=201 if created else 200)


class TemplatePreviewView(TemplateView):
    def post(self, request, company, email_type):
        data = PreviewInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        subject = data.validated_data.get("subject")
        body = data.validated_data.get("body_html")
        if subject is None or body is None:  # preview what is saved
            current = selectors.get_template(request.ctx.company, email_type)
            subject = current["subject"] if subject is None else subject
            body = current["body_html"] if body is None else body
        return Response(services.preview(request.ctx, email_type, subject=subject, body_html=body))


class TemplateTestSendView(TemplateView):
    def post(self, request, company, email_type):
        data = TestSendInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        row = services.send_test(
            request.ctx,
            email_type,
            sender_id=data.validated_data.get("sender_id"),
            request=request,
        )
        return Response(
            {"message_id": str(row.id), "state": row.state, "to": request.ctx.user.email},
            status=202,
        )
