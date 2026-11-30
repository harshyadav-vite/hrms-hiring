"""Files stored in PostgreSQL (L01, ADR-U01-01). Access rules live in ``core.storage``."""

from __future__ import annotations

from django.conf import settings
from django.db import models

from core.base_models import ActivationMixin, BaseModel


class DocumentBlob(models.Model):
    """The bytes, keyed by SHA-256 so identical files are stored once. Never selected in lists."""

    sha256 = models.CharField(max_length=64, primary_key=True)
    data = models.BinaryField()
    size_bytes = models.BigIntegerField()

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(size_bytes__gt=0), name="blob_size_positive"),
        ]


class Document(BaseModel, ActivationMixin):
    SCAN_SKIPPED = "skipped"
    SCAN_CLEAN = "clean"
    SCAN_INFECTED = "infected"
    SCAN_CHOICES = [(SCAN_SKIPPED, "Skipped"), (SCAN_CLEAN, "Clean"), (SCAN_INFECTED, "Infected")]

    company = models.ForeignKey(
        "companies.Company", null=True, blank=True, on_delete=models.RESTRICT, related_name="+"
    )  # null for company-less staff files
    owner_type = models.CharField(max_length=60, db_index=True)  # e.g. "application.resume"
    owner_id = models.UUIDField(null=True, blank=True)  # null while the upload is pending
    kind = models.CharField(max_length=40, blank=True, default="")
    original_filename = models.CharField(max_length=255)
    content_type = models.CharField(max_length=120)
    size_bytes = models.BigIntegerField()
    sha256 = models.ForeignKey(
        DocumentBlob, on_delete=models.RESTRICT, db_column="sha256", related_name="documents"
    )
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.RESTRICT, related_name="+"
    )  # null for candidate uploads
    uploaded_ip = models.GenericIPAddressField(null=True, blank=True)
    scan_status = models.CharField(max_length=10, choices=SCAN_CHOICES, default=SCAN_SKIPPED)

    class Meta:
        indexes = [models.Index(fields=["owner_type", "owner_id"], name="document_owner")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(size_bytes__gt=0), name="document_size_positive"
            ),
        ]
