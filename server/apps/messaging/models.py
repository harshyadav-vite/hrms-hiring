"""Messaging models: per-company email templates (J01) and the WhatsApp structure (built, off).

``OutboundMessage`` itself lives in ``core`` (the pipeline owns it); this app only reads it.
"""

from __future__ import annotations

from django.db import models
from django.db.models import Q
from django.utils import timezone

from core.base_models import BaseModel, CompanyOwned
from core.crypto import EncryptedTextField


class EmailTemplate(BaseModel, CompanyOwned):
    """One version of a company's template for one candidate email type.

    Saving never edits a row: it adds the next version and makes it the only active one, so the
    history of wording is kept. ``subject`` and ``body_html`` are Django template source (merge
    fields such as ``{{ candidate_name }}``); the body is sanitised on save.
    """

    email_type = models.CharField(max_length=40)
    version = models.PositiveIntegerField()
    subject = models.CharField(max_length=300)
    body_html = models.TextField()
    active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["company", "email_type", "version"], name="emailtemplate_unique_version"
            ),
            models.UniqueConstraint(
                fields=["company", "email_type"],
                condition=Q(active=True),
                name="emailtemplate_one_active",
            ),
            models.CheckConstraint(condition=Q(version__gte=1), name="emailtemplate_version_pos"),
        ]
        indexes = [
            models.Index(fields=["company", "email_type", "-version"], name="emailtpl_latest")
        ]

    def __str__(self) -> str:
        return f"{self.email_type} v{self.version}"


class WhatsAppConfig(BaseModel, CompanyOwned):
    """The company's WhatsApp provider settings. Built but switched off: ``active`` is always
    false (database check), and the secrets are write-only through the API."""

    provider_name = models.CharField(max_length=60, blank=True, default="")
    api_base_url = models.CharField(max_length=500, blank=True, default="")
    access_token = EncryptedTextField(null=True, blank=True)
    sender_number = models.CharField(max_length=20, blank=True, default="")  # E.164
    webhook_secret = EncryptedTextField(null=True, blank=True)
    active = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["company"], name="whatsappconfig_one_per_company"),
            models.CheckConstraint(condition=Q(active=False), name="whatsappconfig_off"),
        ]


class WebhookReceipt(models.Model):
    """A webhook signature already accepted (hash only), so a captured request cannot be replayed
    inside its validity window. Rows older than an hour are purged as new ones arrive."""

    signature_hash = models.CharField(max_length=64, unique=True)
    received_at = models.DateTimeField(default=timezone.now, db_index=True)


class WhatsAppTemplate(BaseModel, CompanyOwned):
    """Our email type -> the provider's approved template name and its parameter names."""

    email_type = models.CharField(max_length=40)
    provider_template = models.CharField(max_length=120)
    params = models.JSONField(default=list, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["company", "email_type"], name="whatsapptemplate_unique_type"
            ),
        ]
