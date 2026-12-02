"""WhatsApp settings (``whatsapp.manage``, technical admin only) and the public webhook.

GET  whatsapp                              settings, template map, ``active`` always false
PUT  whatsapp                              save (``active: true`` is refused: no provider connected)
POST /api/v1/public/webhooks/whatsapp/<provider>
        verifies an HMAC-SHA256 signature with the stored secret; a missing or bad signature is a
        401 and is logged. A good one is logged with its size only (no payload, no PII) and changes
        nothing while the channel is off.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import time

import structlog
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response

from apps.messaging.models import WebhookReceipt, WhatsAppConfig
from apps.messaging.services import whatsapp as services
from apps.messaging.whatsapp import (
    REPLAY_WINDOW_SECONDS,
    signature_from,
    timestamp_from,
    timestamp_is_fresh,
    verify_signature,
)
from core.errors import DomainError, Unauthenticated
from core.events import record_event
from core.permissions.drf import require_permission
from core.ratelimit import check_or_raise, client_ip
from core.views import CompanyAPIView, PublicAPIView

log = structlog.get_logger("hrms.messaging.whatsapp")

CanManage = require_permission("whatsapp.manage")
MAX_WEBHOOK_BYTES = 1024 * 1024
WEBHOOK_PER_IP_PER_MINUTE = 60


class TemplateRowSerializer(serializers.Serializer):
    email_type = serializers.CharField(max_length=40)
    provider_template = serializers.CharField(allow_blank=True, max_length=120, required=False)
    params = serializers.ListField(
        child=serializers.CharField(max_length=60), required=False, max_length=50
    )


class WhatsAppInputSerializer(serializers.Serializer):
    provider_name = serializers.CharField(allow_blank=True, required=False, max_length=200)
    api_base_url = serializers.CharField(allow_blank=True, required=False, max_length=1000)
    sender_number = serializers.CharField(allow_blank=True, required=False, max_length=40)
    access_token = serializers.CharField(
        allow_blank=True, required=False, max_length=2000, trim_whitespace=False
    )
    webhook_secret = serializers.CharField(
        allow_blank=True, required=False, max_length=2000, trim_whitespace=False
    )
    active = serializers.BooleanField(required=False)
    templates = TemplateRowSerializer(many=True, required=False, max_length=50)
    expected_updated_at = serializers.DateTimeField(required=False, allow_null=True)


class WhatsAppSettingsView(CompanyAPIView):
    permission_classes = [CanManage]

    def get(self, request, company):
        return Response(services.payload(request.ctx.company))

    def put(self, request, company):
        data = WhatsAppInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return Response(
            services.save_config(request.ctx, dict(data.validated_data), request=request)
        )


def _first_use(signature: str) -> bool:
    """Remember an accepted signature (as a hash). False if it was already used: a replay."""
    digest = hashlib.sha256(signature.strip().lower().removeprefix("sha256=").encode()).hexdigest()
    cutoff = timezone.now() - dt.timedelta(seconds=REPLAY_WINDOW_SECONDS)
    WebhookReceipt.objects.filter(received_at__lt=cutoff).delete()
    try:
        with transaction.atomic():
            WebhookReceipt.objects.create(signature_hash=digest)
    except IntegrityError:
        return False
    return True


class SignatureInvalid(Unauthenticated):
    code = "SIGNATURE_INVALID"
    title = "Signature not valid"


class WhatsAppWebhookView(PublicAPIView):
    """A machine endpoint: no Idempotency-Key or cookies; the body's signature is the credential."""

    idempotent = False

    def post(self, request, provider):
        ip = client_ip(request) or "unknown"
        check_or_raise(f"wa-webhook:{ip}", limit=WEBHOOK_PER_IP_PER_MINUTE, window_seconds=60)
        declared = request.META.get("CONTENT_LENGTH") or "0"
        if declared.isdigit() and int(declared) > MAX_WEBHOOK_BYTES:
            raise DomainError("The request is too large.", code="REQUEST_TOO_LARGE")
        body = request.body  # raw bytes: the signature covers exactly these
        if len(body) > MAX_WEBHOOK_BYTES:
            raise DomainError("The request is too large.", code="REQUEST_TOO_LARGE")
        supplied = signature_from(request.headers)
        stamp = timestamp_from(request.headers)
        match = None
        reason = "missing_signature" if not supplied else "bad_signature"
        if supplied and not timestamp_is_fresh(stamp, now=time.time()):
            reason = "stale_timestamp"  # missing, malformed or outside the +-5 minute window
        elif supplied:
            for config in WhatsAppConfig.objects.filter(
                provider_name__iexact=provider, webhook_secret__isnull=False
            ).select_related("company"):
                if verify_signature(config.webhook_secret or "", body, supplied, stamp or ""):
                    match = config
                    break
            if match is not None and not _first_use(supplied):
                match, reason = None, "replayed"
        if match is None:
            record_event(
                event_type="messaging.whatsapp.webhook_rejected",
                request=request,
                source="public",
                subject_type="messaging.whatsappconfig",
                payload={"provider": provider[:60], "reason": reason, "size": len(body)},
            )
            log.warning("messaging.whatsapp.webhook_rejected", reason=reason, size=len(body))
            raise SignatureInvalid("The signature is missing or not valid.")
        record_event(
            event_type="messaging.whatsapp.webhook_received",
            company=match.company,
            subject=match,
            request=request,
            source="public",
            payload={"provider": provider[:60], "size": len(body)},  # size only: no PII
        )
        log.info("messaging.whatsapp.webhook_received", size=len(body))
        # The channel is off: nothing is parsed and no message state changes.
        return Response({"received": True})
