"""Send log, message detail, Resend and the (i) sent-history API.

GET  outbound-messages               company send log (messages.log.view)
GET  outbound-messages/export        xlsx or csv of the filtered log (messages.log.view)
GET  outbound-messages/<id>          one message (log viewers, or (i) viewers of its application)
POST outbound-messages/<id>/resend   a new message (messages.resend)
GET  applications/<id>/messages      (i) one candidate, newest first (messages.history.view)
POST messages/summary                (i) up to 500 applications (messages.history.view)
"""

from __future__ import annotations

from rest_framework import serializers
from rest_framework.response import Response

from apps.applications.scoping import get_application_for
from apps.messaging import history
from apps.messaging.services import resend as resend_service
from core.errors import ValidationFailed
from core.events import record_event
from core.exporter import ExportColumn, ListExportView
from core.messaging import EMAIL_TYPES
from core.pagination import paginate
from core.permissions.drf import require_any_permission, require_permission
from core.views import CompanyAPIView

CanViewLog = require_permission("messages.log.view")
CanViewHistory = require_permission("messages.history.view")
CanResend = require_permission("messages.resend")
CanOpenMessage = require_any_permission("messages.log.view", "messages.history.view")


def _note_contact_view(request, *, rows: int, message_id=None, screen: str = "Send log") -> None:
    """C12: showing unmasked contact details is logged."""
    payload = {"screen": screen, "rows": rows}
    if message_id:
        payload["message_id"] = str(message_id)
    record_event(
        event_type="pii.contact_viewed",
        company=request.ctx.company,
        request=request,
        payload=payload,
    )


class MessageListView(CompanyAPIView):
    permission_classes = [CanViewLog]

    def get(self, request, company):
        ctx = request.ctx
        unmask = history.can_see_contact(ctx)
        qs = history.filtered_log(history.log_queryset(ctx.company), request.query_params)
        page = paginate(
            qs, request.query_params, to_payload=lambda m: history.row_payload(m, unmask=unmask)
        )
        if unmask and page["results"]:
            _note_contact_view(request, rows=len(page["results"]))
        return Response(page)


class MessageDetailView(CompanyAPIView):
    permission_classes = [CanOpenMessage]

    def get(self, request, company, id):
        ctx = request.ctx
        message = history.get_message_for(ctx, id)
        unmask = history.can_see_contact(ctx)
        if unmask:
            _note_contact_view(request, rows=1, message_id=message.id)
        return Response(
            history.detail_payload(message, unmask=unmask, can_resend=ctx.has("messages.resend"))
        )


class MessageResendView(CompanyAPIView):
    permission_classes = [CanResend]

    def post(self, request, company, id):
        ctx = request.ctx
        fresh = resend_service.resend_message(ctx, id, request=request)
        unmask = history.can_see_contact(ctx)
        fresh = history.log_queryset(ctx.company).get(pk=fresh.pk)
        return Response(history.row_payload(fresh, unmask=unmask), status=201)


class MessageExportView(ListExportView):
    permission = "messages.log.view"
    screen = "Send log"
    filter_spec = history.LOG_FILTERS
    columns = [
        ExportColumn("queuedAt", "Queued", "datetime"),
        ExportColumn("sentAt", "Sent", "datetime"),
        ExportColumn("type", "Email type"),
        ExportColumn("recipient", "Recipient"),
        ExportColumn("subject", "Subject"),
        ExportColumn("sender", "Sender"),
        ExportColumn("triggeredBy", "Triggered by"),
        ExportColumn("state", "State"),
        ExportColumn("attempts", "Attempts", "number"),
        ExportColumn("channel", "Channel"),
    ]

    def get_queryset(self, ctx):
        return history.log_queryset(ctx.company)

    def queryset_for(self, ctx, params):
        return history.filtered_log(self.get_queryset(ctx), params)

    def get(self, request, company):
        response = super().get(request, company)
        ctx = request.ctx
        if history.can_see_contact(ctx) and response.status_code in (200, 202):
            # an export with unmasked recipients is a contact view too (C12)
            count = self.queryset_for(ctx, request.query_params).order_by().count()
            _note_contact_view(request, rows=count, screen="Send log export")
        return response

    def row(self, obj, ctx) -> dict:
        row = history.row_payload(obj, unmask=history.can_see_contact(ctx))
        return {
            "queuedAt": row["queued_at"],
            "sentAt": row["sent_at"],
            "type": row["type_label"],
            "recipient": ", ".join(row["to"]),
            "subject": row["subject"],
            "sender": row["from_email"],
            "triggeredBy": row["triggered_by"],
            "state": row["state"].replace("_", " ").title(),
            "attempts": row["attempts"],
            "channel": row["channel"].title(),
        }


# --- (i) sent history ---------------------------------------------------------------------------


class ApplicationMessagesView(CompanyAPIView):
    permission_classes = [CanViewHistory]

    def get(self, request, company, id):
        ctx = request.ctx
        application = get_application_for(ctx, id, need="messages.history.view")
        email_type = request.query_params.get("type") or None
        if email_type and email_type not in EMAIL_TYPES:
            raise ValidationFailed(
                "Choose a known email type.", field_errors={"type": ["Unknown email type."]}
            )
        return Response(history.application_history(ctx.company, application.pk, email_type))


class SummaryInputSerializer(serializers.Serializer):
    application_ids = serializers.ListField(
        child=serializers.UUIDField(), min_length=1, max_length=history.SUMMARY_MAX_IDS
    )
    email_type = serializers.ChoiceField(choices=list(EMAIL_TYPES), required=False, allow_null=True)


class MessageSummaryView(CompanyAPIView):
    permission_classes = [CanViewHistory]

    def post(self, request, company):
        data = SummaryInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return Response(
            history.summary(
                request.ctx,
                data.validated_data["application_ids"],
                data.validated_data.get("email_type"),
            )
        )
