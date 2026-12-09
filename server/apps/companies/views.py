"""Company setup endpoints (company area). Every one needs ``companies.manage`` or
``senders.manage`` (technical admin only); none returns a secret."""

from __future__ import annotations

from rest_framework.response import Response

from apps.companies import selectors
from apps.companies.serializers import (
    DeactivateSerializer,
    DomainsInputSerializer,
    OriginsInputSerializer,
    SenderCreateSerializer,
    SenderUpdateSerializer,
    SettingsInputSerializer,
    SmtpInputSerializer,
)
from apps.companies.services import logo as logo_service
from apps.companies.services import senders as sender_service
from apps.companies.services import smtp_config
from apps.companies.services import update_settings as svc
from core.errors import NotFound, ValidationFailed
from core.filters import EnumFilter, FilterSpec, apply_filters
from core.pagination import paginate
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
    atomic_writes = False  # network round trip: the service commits its own short transaction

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


SENDER_SPEC = FilterSpec(
    fields={"status": EnumFilter("status", choices=("active", "inactive"))},
    search=["from_name", "from_email"],
    sort={
        "isDefault": "is_default",
        "fromName": "from_name",
        "fromEmail": "from_email",
        "lastTestedAt": "last_tested_at",
        "createdAt": "created_at",
    },
    default_sort="-isDefault,fromName",
)


class SenderListView(SendersManageView):
    def get(self, request, company):
        qs = apply_filters(
            selectors.senders_queryset(request.ctx.company), request.query_params, SENDER_SPEC
        )
        return Response(paginate(qs, request.query_params, to_payload=selectors.sender_payload))

    def post(self, request, company):
        data = SenderCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        sender = sender_service.create_sender(
            ctx=request.ctx, data=data.validated_data, request=request
        )
        return Response(selectors.sender_payload(sender), status=201)


class SenderOptionsView(CompanyAPIView):
    """The From dropdown for every send dialog: any member of the company, no secrets."""

    def get(self, request, company):
        return Response({"results": selectors.list_senders(request.ctx.company)})


class SenderDetailView(SendersManageView):
    def get(self, request, company, id):
        sender = selectors.senders_queryset(request.ctx.company).filter(pk=id).first()
        if sender is None:
            raise NotFound("We could not find that sender.")
        return Response(selectors.sender_payload(sender))

    def patch(self, request, company, id):
        data = SenderUpdateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = dict(data.validated_data)
        expected = values.pop("expected_updated_at", None)
        sender = sender_service.update_sender(
            ctx=request.ctx,
            sender_id=id,
            data=values,
            request=request,
            expected_updated_at=expected,
        )
        return Response(selectors.sender_payload(sender))


class SenderTestView(SendersManageView):
    throttle_classes = [throttle("sender-test", "6/m")]
    atomic_writes = False  # the message is committed before the network send (see run_test)

    def post(self, request, company, id):
        result = sender_service.run_test(ctx=request.ctx, sender_id=id, request=request)
        if not result["ok"]:
            raise ValidationFailed(
                "The test message could not be sent.",
                code="SMTP_TEST_FAILED",
                field_errors={"sender": [result["detail"]]},
            )
        return Response(result)


class SenderDefaultView(SendersManageView):
    def post(self, request, company, id):
        sender = sender_service.set_default(ctx=request.ctx, sender_id=id, request=request)
        return Response(selectors.sender_payload(sender))


class SenderDeactivateView(SendersManageView):
    def post(self, request, company, id):
        data = DeactivateSerializer(data=request.data or {})
        data.is_valid(raise_exception=True)
        sender = sender_service.deactivate(
            ctx=request.ctx,
            sender_id=id,
            reason=data.validated_data.get("reason", ""),
            request=request,
        )
        return Response(selectors.sender_payload(sender))


class SenderActivateView(SendersManageView):
    def post(self, request, company, id):
        sender = sender_service.activate(ctx=request.ctx, sender_id=id, request=request)
        return Response(selectors.sender_payload(sender))


class SetupStatusView(CompanyAPIView):
    """The checklist behind the set-up banner. Any member may read it (booleans only)."""

    def get(self, request, company):
        return Response(selectors.setup_status(request.ctx.company))
