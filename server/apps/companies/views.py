"""Company setup endpoints (company area). Every one needs ``companies.manage`` or
``senders.manage`` (technical admin only); none returns a secret."""

from __future__ import annotations

from rest_framework.response import Response

from apps.companies import selectors
from apps.companies.serializers import (
    DomainsInputSerializer,
    OriginsInputSerializer,
    SettingsInputSerializer,
    SmtpInputSerializer,
)
from apps.companies.services import logo as logo_service
from apps.companies.services import smtp_config
from apps.companies.services import update_settings as svc
from core.errors import ValidationFailed
from core.permissions.drf import require_permission
from core.ratelimit import throttle
from core.views import CompanyAPIView


class ManageView(CompanyAPIView):
    permission_classes = [require_permission("companies.manage")]


class SettingsView(ManageView):
    def get(self, request, company):
        return Response(selectors.settings_payload(request.ctx.company))

    def patch(self, request, company):
        data = SettingsInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = dict(data.validated_data)
        expected = values.pop("expected_updated_at", None)
        updated = svc.update_settings(
            ctx=request.ctx, data=values, request=request, expected_updated_at=expected
        )
        return Response(selectors.settings_payload(updated))


class LogoView(ManageView):
    def post(self, request, company):
        updated = logo_service.set_logo(
            ctx=request.ctx, upload=request.FILES.get("file"), request=request
        )
        return Response(selectors.settings_payload(updated))

    def delete(self, request, company):
        updated = logo_service.remove_logo(ctx=request.ctx, request=request)
        return Response(selectors.settings_payload(updated))


class AllowedDomainsView(ManageView):
    def get(self, request, company):
        return Response(selectors.allowed_domains_payload(request.ctx.company))

    def put(self, request, company):
        data = DomainsInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        updated = svc.set_allowed_domains(
            ctx=request.ctx,
            domains=data.validated_data["domains"],
            request=request,
            expected_updated_at=data.validated_data.get("expected_updated_at"),
        )
        return Response(selectors.allowed_domains_payload(updated))


class AllowedOriginsView(ManageView):
    def get(self, request, company):
        return Response(selectors.allowed_origins_payload(request.ctx.company))

    def put(self, request, company):
        data = OriginsInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        updated = svc.set_allowed_origins(
            ctx=request.ctx,
            origins=data.validated_data["origins"],
            request=request,
            expected_updated_at=data.validated_data.get("expected_updated_at"),
        )
        return Response(selectors.allowed_origins_payload(updated))


class SendersManageView(CompanyAPIView):
    permission_classes = [require_permission("senders.manage")]


class SmtpView(SendersManageView):
    def get(self, request, company):
        return Response(selectors.smtp_payload(request.ctx.company))

    def put(self, request, company):
        data = SmtpInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        smtp_config.save_smtp_config(
            ctx=request.ctx,
            data=data.validated_data,
            request=request,
            expected_updated_at=data.validated_data.get("expected_updated_at"),
        )
        return Response(selectors.smtp_payload(request.ctx.company))


class SmtpTestView(SendersManageView):
    throttle_classes = [throttle("smtp-test", "6/m")]

    def post(self, request, company):
        result = smtp_config.run_test(ctx=request.ctx, request=request)
        if not result["ok"]:
            failed = {k: [result[k]["detail"]] for k in ("smtp", "imap") if not result[k]["ok"]}
            raise ValidationFailed(
                "The mail server test failed. See the details below.",
                code="SMTP_TEST_FAILED",
                field_errors=failed,
            )
        return Response(result)
