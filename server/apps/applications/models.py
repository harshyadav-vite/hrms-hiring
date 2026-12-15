"""Applications and what hangs off them (CONTRACTS 5.1). The stage machine is
``apps.applications.kernel``; every write to ``stage`` goes through ``move_stage``.

PII classes (security-compliance-guide section 1) are noted per field as ``pii:``.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Lower

from apps.applications.appendonly import AppendOnlyModel
from core.base_models import ActivationMixin, BaseModel, CompanyOwned
from core.crypto import EncryptedTextField, decrypt_json, encrypt_json

CORE_STAGES = (
    "applied",
    "screening",
    "shortlisted",
    "interview",
    "documents",
    "offer",
    "hired",
    "rejected",
    "withdrawn",
    "offer_declined",
)
# Stages in which the application is no longer live (``is_open`` is False). Terminal for good are
# hired, withdrawn and offer_declined (AS-23); rejected can be restored by the HR admin.
CLOSED_STAGES = ("hired", "rejected", "withdrawn", "offer_declined")
TERMINAL_STAGES = ("hired", "withdrawn", "offer_declined")
CUSTOM_PREFIX = "custom:"
CUSTOM_STAGE_REGEX = r"^custom:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"

HIDDEN_VALUE = "Hidden"  # what a sensitive answer shows to a viewer who may not see it

MOVE_SOURCES = (
    "candidate.submit",
    "manual",
    "interviews.schedule",
    "documents.request",
    "documents.cancel",
    "offers.release",
    "offers.withdraw",
    "offers.accept",
    "offers.decline",
    "restore",
    "candidate.withdraw",
)


class Application(BaseModel, CompanyOwned):
    """One candidate's application to one job post. ``company`` equals ``job_post.company``."""

    number = models.CharField(max_length=40, unique=True)  # VDTC-AUD-2026-0042 (D06)
    job_post = models.ForeignKey(
        "jobs.JobPost", on_delete=models.RESTRICT, related_name="applications"
    )
    candidate = models.ForeignKey(
        "candidates.Candidate", on_delete=models.RESTRICT, related_name="applications"
    )
    form_version = models.ForeignKey(
        "forms.FormVersion", on_delete=models.RESTRICT, related_name="applications"
    )
    stage = models.CharField(max_length=60, default="applied")  # core key or custom:<id>
    stage_before_rejection = models.CharField(max_length=60, blank=True, default="")
    status_token_hash = models.CharField(max_length=64, unique=True)  # pii: derived, never returned
    # The raw status token, Fernet-encrypted, so routine emails can carry the same link again
    # (``apps.candidates.status_links.status_link_for``). Lookups stay by hash; never returned.
    status_token_enc = EncryptedTextField(null=True, blank=True)  # pii: secret
    submitted_at = models.DateTimeField()
    submitted_ip = models.GenericIPAddressField(null=True, blank=True)  # pii: ip
    declaration_at = models.DateTimeField(null=True, blank=True)  # AS-05
    knockout_flags = models.JSONField(default=list, blank=True)  # F11, flag only
    withdrawn_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.ForeignKey(
        "masters.RejectionReason",
        null=True,
        blank=True,
        on_delete=models.RESTRICT,
        related_name="applications",
    )
    is_open = models.BooleanField(default=True)  # maintained by move_stage; checked below
    # The candidate id while the job's "one application per email" setting was ON at submit time,
    # NULL when it was OFF. The partial unique index below uses it, so with the setting ON the
    # database refuses a second open application of the same candidate to the same job, and with
    # it OFF it allows one (orchestrator decision 01-12-2026).
    dedupe_key = models.UUIDField(null=True, blank=True, editable=False)

    class Meta:
        indexes = [
            models.Index(fields=["company", "stage"], name="application_company_stage"),
            models.Index(fields=["job_post", "stage"], name="application_job_stage"),
            models.Index(fields=["candidate"], name="application_candidate"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["job_post", "dedupe_key"],
                condition=Q(is_open=True) & Q(dedupe_key__isnull=False),
                name="application_one_open_per_job_candidate",
            ),
            models.CheckConstraint(
                condition=Q(dedupe_key__isnull=True) | Q(dedupe_key=F("candidate")),
                name="application_dedupe_key_is_candidate",
            ),
            models.CheckConstraint(
                condition=Q(stage__in=CORE_STAGES) | Q(stage__regex=CUSTOM_STAGE_REGEX),
                name="application_stage_valid",
            ),
            models.CheckConstraint(  # is_open is exactly "stage is not closed"
                condition=(Q(is_open=True) & ~Q(stage__in=CLOSED_STAGES))
                | (Q(is_open=False) & Q(stage__in=CLOSED_STAGES)),
                name="application_is_open_matches_stage",
            ),
            models.CheckConstraint(  # restore needs somewhere to go back to
                condition=~Q(stage="rejected") | ~Q(stage_before_rejection=""),
                name="application_rejected_has_previous_stage",
            ),
            models.CheckConstraint(
                condition=~Q(stage="withdrawn") | Q(withdrawn_at__isnull=False),
                name="application_withdrawn_has_date",
            ),
        ]

    def __str__(self) -> str:
        return self.number


class Answer(BaseModel):
    """One answer to one form question. A sensitive answer (compensation, F12) is never stored in
    ``value``: it goes encrypted into ``value_enc`` (check constraint). Use ``set_value`` /
    ``get_value(can_view_sensitive=...)``; ``value_enc`` itself is ciphertext, useless if leaked."""

    application = models.ForeignKey(Application, on_delete=models.RESTRICT, related_name="answers")
    question_id = models.CharField(max_length=60)
    value = models.JSONField(null=True, blank=True)  # pii: per the question's class
    value_enc = models.BinaryField(null=True, blank=True)  # pii: sensitive_pii, Fernet token
    sensitive = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["application", "question_id"], name="answer_unique_question"
            ),
            models.CheckConstraint(  # sensitive answers are never plaintext
                condition=Q(sensitive=False) | Q(value__isnull=True),
                name="answer_sensitive_not_plaintext",
            ),
            models.CheckConstraint(  # ...and only sensitive answers are encrypted
                condition=Q(sensitive=True) | Q(value_enc__isnull=True),
                name="answer_encrypted_only_if_sensitive",
            ),
        ]

    def set_value(self, value, *, sensitive: bool) -> None:
        self.sensitive = sensitive
        if sensitive:
            self.value = None
            self.value_enc = encrypt_json(value) if value is not None else None
        else:
            self.value = value
            self.value_enc = None

    def get_value(self, *, can_view_sensitive: bool):
        """The plain value. A sensitive answer is decrypted only when ``can_view_sensitive`` is
        true (the viewer holds ``applications.compensation.view`` and gave a reason, C12); otherwise
        it returns ``HIDDEN_VALUE`` without touching the ciphertext. Non-sensitive answers are
        returned either way."""
        if not self.sensitive:
            return self.value
        if not can_view_sensitive:
            return HIDDEN_VALUE
        return decrypt_json(bytes(self.value_enc)) if self.value_enc is not None else None


class StageMove(BaseModel, AppendOnlyModel):
    """Append-only history of stage changes. The first row of an application has an empty
    ``from_stage`` (source ``candidate.submit``)."""

    application = models.ForeignKey(
        Application, on_delete=models.RESTRICT, related_name="stage_moves"
    )
    from_stage = models.CharField(max_length=60, blank=True, default="")
    to_stage = models.CharField(max_length=60)
    source = models.CharField(max_length=30)
    reason = models.TextField(blank=True, default="")
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.RESTRICT, related_name="+"
    )  # null = the candidate or the system

    class Meta:
        indexes = [models.Index(fields=["application", "created_at"], name="stagemove_app_created")]
        constraints = [
            models.CheckConstraint(
                condition=Q(source__in=MOVE_SOURCES), name="stagemove_source_valid"
            ),
        ]


class Note(BaseModel):
    """Internal staff note. Stored encrypted (it may mention salary or health). pii: sensitive."""

    application = models.ForeignKey(Application, on_delete=models.RESTRICT, related_name="notes")
    body = EncryptedTextField()
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.RESTRICT, related_name="+"
    )


class Tag(BaseModel, ActivationMixin, CompanyOwned):
    """A company-wide applicant tag (names are case-insensitively unique per company).

    ``status`` switches a tag off (no new uses, existing links stay). A tag merged into another is
    inactive with ``merged_into`` set; its name stays reserved and resolves to the target.
    """

    name = models.CharField(max_length=60)
    merged_into = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.RESTRICT, related_name="merged_from"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(Lower("name"), "company", name="tag_unique_name_ci"),
            models.CheckConstraint(
                condition=~Q(merged_into=F("id")), name="tag_not_merged_into_itself"
            ),
        ]

    def save(self, *args, **kwargs):
        self.name = (self.name or "").strip()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.name


class ApplicationTag(BaseModel):
    application = models.ForeignKey(
        Application, on_delete=models.RESTRICT, related_name="application_tags"
    )
    tag = models.ForeignKey(Tag, on_delete=models.RESTRICT, related_name="application_tags")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["application", "tag"], name="applicationtag_unique")
        ]
