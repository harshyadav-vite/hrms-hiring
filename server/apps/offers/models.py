"""Offer templates, previews, released letters and the hiring record (plan "Documents and the
offer letter"). Services, rendering and screens are U14 and U27.

An ``OfferLetter`` is immutable once released: only its state and the candidate's response may
change, and the state only moves away from ``released`` (database trigger, inline in
the initial migration).
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q

from core.base_models import BaseModel, CompanyOwned

LETTER_STATES = ["released", "accepted", "declined", "withdrawn", "superseded"]


class OfferTemplate(BaseModel, CompanyOwned):
    name = models.CharField(max_length=200)
    version = models.PositiveIntegerField(default=1)
    document = models.ForeignKey("core.Document", on_delete=models.RESTRICT, related_name="+")
    merge_fields = models.JSONField(default=list, blank=True)
    salary_check_passed = models.BooleanField(default=False)  # I04
    is_draft_seed = models.BooleanField(default=False)  # I03: placeholder drafted by the builder

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["company", "name", "version"], name="offertemplate_unique_version"
            ),
            models.CheckConstraint(condition=Q(version__gte=1), name="offertemplate_version_gte1"),
        ]

    def save(self, *args, **kwargs):
        self.name = (self.name or "").strip()
        super().save(*args, **kwargs)


class JobOfferTemplate(BaseModel):
    """The template a job's offers are made from (tab 6). It stores the version that was chosen;
    letters use the *latest* version of the same name at release time (AS-20), see
    ``apps.offers.selectors.job_offer_template``."""

    job_post = models.OneToOneField(
        "jobs.JobPost", on_delete=models.RESTRICT, related_name="offer_template_choice"
    )
    template = models.ForeignKey(OfferTemplate, on_delete=models.RESTRICT, related_name="+")


class OfferPreview(BaseModel):
    """A preview PDF. Previews never use up a reference number (AS-20)."""

    application = models.ForeignKey(
        "applications.Application", on_delete=models.RESTRICT, related_name="offer_previews"
    )
    template = models.ForeignKey(OfferTemplate, on_delete=models.RESTRICT, related_name="+")
    inputs = models.JSONField(default=dict)
    inputs_hash = models.CharField(max_length=64)
    pdf = models.ForeignKey("core.Document", on_delete=models.RESTRICT, related_name="+")
    used_at = models.DateTimeField(null=True, blank=True)  # set once a release or revise used it


class OfferLetter(BaseModel):
    """pii: the accepting candidate's typed name and IP."""

    STATE_CHOICES = [
        ("released", "Released"),
        ("accepted", "Accepted"),
        ("declined", "Declined"),
        ("withdrawn", "Withdrawn"),
        ("superseded", "Superseded"),
    ]

    application = models.ForeignKey(
        "applications.Application", on_delete=models.RESTRICT, related_name="offer_letters"
    )
    template = models.ForeignKey(OfferTemplate, on_delete=models.RESTRICT, related_name="+")
    reference_no = models.CharField(max_length=60, unique=True)  # VDTC/HR/OL/2026-27/0003 (D08)
    designation = models.CharField(max_length=200)
    joining_date = models.DateField()
    accept_by = models.DateField()
    pdf = models.ForeignKey("core.Document", on_delete=models.RESTRICT, related_name="+")
    released_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.RESTRICT, related_name="+"
    )
    released_at = models.DateTimeField()
    state = models.CharField(max_length=12, choices=STATE_CHOICES, default="released")
    supersedes = models.OneToOneField(
        "self", null=True, blank=True, on_delete=models.RESTRICT, related_name="superseded_by"
    )
    response_reason = models.TextField(blank=True, default="")
    responded_at = models.DateTimeField(null=True, blank=True)
    responded_ip = models.GenericIPAddressField(null=True, blank=True)  # pii: ip
    accepted_name = models.CharField(max_length=200, blank=True, default="")  # I06
    # Why the letter was revised (kept on the new letter) or withdrawn (kept on the old one).
    # Staff-only text: never in a public payload or an email.
    revise_reason = models.TextField(blank=True, default="")
    withdraw_reason = models.TextField(blank=True, default="")
    withdrawn_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(  # one live offer per application
                fields=["application"],
                condition=Q(state="released"),
                name="offerletter_one_released_per_application",
            ),
            models.CheckConstraint(
                condition=Q(state__in=LETTER_STATES), name="offerletter_state_valid"
            ),
            models.CheckConstraint(
                condition=~Q(state="accepted")
                | (Q(responded_at__isnull=False) & ~Q(accepted_name="")),
                name="offerletter_accepted_has_response",
            ),
            models.CheckConstraint(
                condition=~Q(state="declined") | Q(responded_at__isnull=False),
                name="offerletter_declined_has_response",
            ),
        ]


class HiringRecord(BaseModel):
    """The PDF summary of a hire, made when the application reaches Hired. HR admin only."""

    application = models.OneToOneField(
        "applications.Application", on_delete=models.RESTRICT, related_name="hiring_record"
    )
    pdf = models.ForeignKey("core.Document", on_delete=models.RESTRICT, related_name="+")
    generated_at = models.DateTimeField()
