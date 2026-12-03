"""Candidates (one person across jobs and companies), email OTPs and trusted devices.

Public apply/status flows are U15 / U20. PII classes (security-compliance-guide section 1) are
noted per field as ``pii:``.
"""

from __future__ import annotations

from django.db import models
from django.db.models import Q

from core.base_models import BaseModel

OTP_PURPOSES = ["apply", "status"]


class Candidate(BaseModel):
    """A person. ``email_hash`` is the keyed hash of the *normalised* email (K02): one row per
    person, however they type their address."""

    full_name = models.CharField(max_length=200)  # pii: pii
    email = models.EmailField(max_length=254)  # pii: pii (masked for staff without contact.view)
    email_hash = models.CharField(max_length=64, unique=True)  # pii: derived, never returned
    phone = models.CharField(max_length=20, blank=True, default="")  # pii: pii, E.164 (D05)
    phone_hash = models.CharField(max_length=64, blank=True, default="", db_index=True)
    email_verified_at = models.DateTimeField(null=True, blank=True)
    whatsapp_opt_in = models.BooleanField(default=False)  # AS-14
    whatsapp_opt_in_at = models.DateTimeField(null=True, blank=True)
    whatsapp_opt_in_ip = models.GenericIPAddressField(null=True, blank=True)  # pii: ip

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(whatsapp_opt_in=False) | Q(whatsapp_opt_in_at__isnull=False),
                name="candidate_optin_has_time",
            ),
            models.CheckConstraint(condition=~Q(email_hash=""), name="candidate_email_hash_set"),
        ]

    def save(self, *args, **kwargs):
        self.full_name = (self.full_name or "").strip()  # D14
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.full_name


class EmailOtp(BaseModel):
    """A one-time code sent to an email (10 minutes, 5 tries). Only the keyed hash of the code is
    stored. pii: ip."""

    PURPOSE_CHOICES = [("apply", "Apply"), ("status", "Status")]

    email_hash = models.CharField(max_length=64)
    purpose = models.CharField(max_length=10, choices=PURPOSE_CHOICES)
    code_hash = models.CharField(max_length=64)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    ip = models.GenericIPAddressField(null=True, blank=True)
    consumed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["email_hash", "purpose", "-created_at"], name="emailotp_lookup")
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(purpose__in=OTP_PURPOSES), name="emailotp_purpose_valid"
            ),
        ]


class CandidateDevice(BaseModel):
    """A browser trusted for 30 days after an OTP (C10). Only the keyed hash of the cookie token
    is stored."""

    email_hash = models.CharField(max_length=64, db_index=True)
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    last_used_at = models.DateTimeField(null=True, blank=True)


class UsedFormToken(BaseModel):
    """A form token that has been spent on a submit (U15 review M1): one row per ``jti``, unique,
    so a token can be used once. Bound to the job and to the verified email that used it.
    pii: derived hash only."""

    jti = models.CharField(max_length=64, unique=True)
    job_id = models.UUIDField(db_index=True)
    email_hash = models.CharField(max_length=64)
    used_at = models.DateTimeField(auto_now_add=True)


class PendingUpload(BaseModel):
    """Ties a file uploaded on the apply form (``Document`` with ``owner_type`` ``application.pending``)
    to the person, job and question it was uploaded for (U20).

    At submit the server accepts an ``uploadId`` only when a row exists for the same verified email
    hash, the same job and the same question, so an upload id from another apply session or job is
    refused. The file's name, size and type are always read from the stored ``Document``, never from
    what the browser claims. The row is removed once the file is attached to the application.
    pii: derived hash only.
    """

    document = models.OneToOneField(
        "core.Document", on_delete=models.CASCADE, related_name="pending_upload"
    )
    email_hash = models.CharField(max_length=64)
    job_id = models.UUIDField()
    question_id = models.CharField(max_length=64)

    class Meta:
        indexes = [models.Index(fields=["email_hash", "job_id"], name="pendingupload_session")]
