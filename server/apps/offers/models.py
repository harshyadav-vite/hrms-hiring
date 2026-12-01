"""Offer templates, previews, released letters and the hiring record (plan "Documents and the
offer letter"). Services, rendering and screens are U14 and U27.

An ``OfferLetter`` is immutable once released: only its state and the candidate's response may
change (database trigger, see ``offer_letter_lock_operations``).
"""

from __future__ import annotations

from django.conf import settings
from django.db import migrations, models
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


class OfferPreview(BaseModel):
    """A preview PDF. Previews never use up a reference number (AS-20)."""

    application = models.ForeignKey(
        "applications.Application", on_delete=models.RESTRICT, related_name="offer_previews"
    )
    template = models.ForeignKey(OfferTemplate, on_delete=models.RESTRICT, related_name="+")
    inputs = models.JSONField(default=dict)
    inputs_hash = models.CharField(max_length=64)
    pdf = models.ForeignKey("core.Document", on_delete=models.RESTRICT, related_name="+")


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


OFFER_LETTER_LOCK_SQL = """
CREATE OR REPLACE FUNCTION hrms_offer_letter_lock() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'offer letters are never deleted'
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF NEW.application_id <> OLD.application_id OR NEW.template_id <> OLD.template_id
       OR NEW.reference_no <> OLD.reference_no OR NEW.designation <> OLD.designation
       OR NEW.joining_date <> OLD.joining_date OR NEW.accept_by <> OLD.accept_by
       OR NEW.pdf_id <> OLD.pdf_id OR NEW.released_by_id <> OLD.released_by_id
       OR NEW.released_at <> OLD.released_at
       OR NEW.supersedes_id IS DISTINCT FROM OLD.supersedes_id THEN
        RAISE EXCEPTION 'a released offer letter is immutable'
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""


def offer_letter_lock_operations() -> list:
    """Migration operations that make a letter's content immutable (state and response may move)."""
    return [
        migrations.RunSQL(OFFER_LETTER_LOCK_SQL, migrations.RunSQL.noop),
        migrations.RunSQL(
            "CREATE TRIGGER offers_offerletter_lock BEFORE UPDATE OR DELETE ON offers_offerletter "
            "FOR EACH ROW EXECUTE FUNCTION hrms_offer_letter_lock();",
            "DROP TRIGGER IF EXISTS offers_offerletter_lock ON offers_offerletter;",
        ),
    ]
