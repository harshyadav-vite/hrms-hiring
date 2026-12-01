"""The outbound message log (CONTRACTS section 4.16). The row is the record of what was sent."""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.utils import timezone

from core.base_models import BaseModel


class OutboundMessage(BaseModel):
    STATE_QUEUED = "queued"
    STATE_SENDING = "sending"
    STATE_SENT = "sent"
    STATE_FAILED = "failed"
    STATE_CHANNEL_OFF = "channel_off"
    STATES = [
        (STATE_QUEUED, "Queued"),
        (STATE_SENDING, "Sending"),
        (STATE_SENT, "Sent"),
        (STATE_FAILED, "Failed"),
        (STATE_CHANNEL_OFF, "Channel off"),
    ]

    company = models.ForeignKey("companies.Company", on_delete=models.RESTRICT, related_name="+")
    channel = models.CharField(
        max_length=10, choices=[("email", "Email"), ("whatsapp", "WhatsApp")], default="email"
    )
    email_type = models.CharField(max_length=40, db_index=True)
    application_id = models.UUIDField(null=True, blank=True)  # no FK: this app sits below
    candidate_id = models.UUIDField(null=True, blank=True)
    recipient_user_id = models.UUIDField(null=True, blank=True)
    sender_id = models.UUIDField(null=True, blank=True)
    from_email = models.CharField(max_length=254, blank=True, default="")
    from_name = models.CharField(max_length=200, blank=True, default="")
    to = models.JSONField(default=list)
    cc = models.JSONField(default=list, blank=True)
    bcc = models.JSONField(default=list, blank=True)
    subject = models.TextField()
    body_html = models.TextField()
    body_text = models.TextField(blank=True, default="")
    body_hash = models.CharField(max_length=64)
    attachments = models.JSONField(default=list, blank=True)  # [{"document_id", "filename"}]
    ics = models.JSONField(null=True, blank=True)  # IcsEvent fields, rebuilt into bytes at delivery
    triggered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.RESTRICT, related_name="+"
    )
    state = models.CharField(max_length=12, choices=STATES, default=STATE_QUEUED, db_index=True)
    error_code = models.CharField(max_length=60, blank=True, default="")
    error = models.TextField(blank=True, default="")
    attempts = models.PositiveSmallIntegerField(default=0)
    provider_message_id = models.CharField(max_length=200, blank=True, default="")
    queued_at = models.DateTimeField(default=timezone.now)
    sent_at = models.DateTimeField(null=True, blank=True)
    dedupe_key = models.CharField(max_length=200, null=True, blank=True)
    redirected_to = models.JSONField(null=True, blank=True)  # dev redirect: the original recipients

    class Meta:
        indexes = [models.Index(fields=["application_id", "queued_at"], name="outbound_app_queued")]
        constraints = [
            models.UniqueConstraint(
                fields=["company", "dedupe_key"],
                condition=models.Q(dedupe_key__isnull=False),
                name="outbound_unique_dedupe",
            ),
        ]
