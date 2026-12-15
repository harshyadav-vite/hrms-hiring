"""Master lists per company. CRUD screens and employment-type seeding are U09."""

from __future__ import annotations

from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower, Upper

from core.base_models import ActivationMixin, BaseModel, CompanyOwned

MAX_SKILL_LEN = 60  # the job form's own cap (jobs.services.update_job), so a skill always fits

REASON_CATEGORIES: tuple[tuple[str, str], ...] = (
    ("offer_decline", "Offer declined by candidate"),
    ("offer_withdraw", "Offer withdrawn"),
    ("offer_revise", "Offer revised"),
    ("candidate_withdraw", "Candidate withdraws application"),
    ("document_reupload", "Document sent back"),
    ("interview_cancel", "Interview cancelled"),
    ("interview_postpone", "Interview postponed"),
    ("interview_cant_attend", "Candidate cannot attend interview"),
)

# The categories a candidate may be shown on public pages (status page, offer answer, interview
# decline). Every other category is staff-only. U54 builds the public `reasonOptions` from this
# constant; the client's `public` flags (masterLists.ts) are pinned to it by a test.
CANDIDATE_REASON_CATEGORIES: tuple[str, ...] = (
    "offer_decline",
    "candidate_withdraw",
    "interview_cant_attend",
)


class Department(BaseModel, ActivationMixin, CompanyOwned):
    name = models.CharField(max_length=120)
    code = models.CharField(max_length=16)  # used in application numbers: VDTC-AUD-2026-0042

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["company", "code"], name="department_unique_company_code"
            ),
            models.CheckConstraint(
                condition=models.Q(code=Upper("code")), name="department_code_upper"
            ),
        ]

    def save(self, *args, **kwargs):
        self.name = (self.name or "").strip()
        self.code = (self.code or "").strip().upper()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.name


class Location(BaseModel, ActivationMixin, CompanyOwned):
    name = models.CharField(max_length=120)
    code = models.CharField(max_length=16, blank=True, default="")
    # Where interviews are held (V1.6): offered as the venue when scheduling.
    address = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        constraints = [
            # Names are unique ignoring case, enforced by the database (AS-70).
            models.UniqueConstraint(
                "company", Lower("name"), name="location_unique_company_name_ci"
            ),
            models.CheckConstraint(
                condition=models.Q(code=Upper("code")), name="location_code_upper"
            ),
            # A code is optional; when given it is unique per company (AS-65).
            models.UniqueConstraint(
                fields=["company", "code"],
                condition=~models.Q(code=""),
                name="location_unique_company_code",
            ),
        ]

    def save(self, *args, **kwargs):
        self.name = (self.name or "").strip()
        self.code = (self.code or "").strip().upper()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.name


class EmploymentType(BaseModel, ActivationMixin, CompanyOwned):
    name = models.CharField(max_length=80)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                "company", Lower("name"), name="employmenttype_unique_company_name_ci"
            ),
        ]

    def __str__(self) -> str:
        return self.name


class RejectionReason(BaseModel, ActivationMixin, CompanyOwned):
    label = models.CharField(max_length=200)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                "company", Lower("label"), name="rejectionreason_unique_company_label_ci"
            ),
        ]

    def __str__(self) -> str:
        return self.label


class Skill(BaseModel, ActivationMixin, CompanyOwned):
    """A skill HR offers as a suggestion on jobs. Jobs keep the plain text (a snapshot)."""

    name = models.CharField(max_length=MAX_SKILL_LEN)

    class Meta:
        constraints = [
            models.UniqueConstraint("company", Lower("name"), name="skill_unique_company_name_ci"),
        ]

    def __str__(self) -> str:
        return self.name


class Qualification(BaseModel, ActivationMixin, CompanyOwned):
    name = models.CharField(max_length=120)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                "company", Lower("name"), name="qualification_unique_company_name_ci"
            ),
        ]

    def __str__(self) -> str:
        return self.name


class AnswerList(BaseModel, ActivationMixin, CompanyOwned):
    """A named list of options a form question can be filled from (copied into the form)."""

    name = models.CharField(max_length=120)
    description = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                "company", Lower("name"), name="answerlist_unique_company_name_ci"
            ),
        ]

    def __str__(self) -> str:
        return self.name


class AnswerListItem(BaseModel, CompanyOwned):
    """One option of an answer list. The id is stable across renames and reordering."""

    answer_list = models.ForeignKey(AnswerList, on_delete=models.CASCADE, related_name="items")
    label = models.CharField(max_length=200)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["position", "created_at"]
        constraints = [
            models.UniqueConstraint(
                "answer_list", Lower("label"), name="answerlistitem_unique_list_label_ci"
            ),
        ]

    def __str__(self) -> str:
        return self.label


class ReasonOption(BaseModel, ActivationMixin, CompanyOwned):
    """A pick-list entry for the reason a person gives (offer declined, interview cancelled, ...).

    Consumers store the chosen *text* in their own record; nothing points at this row, so a later
    rename or switching off never changes history.
    """

    category = models.CharField(max_length=30, choices=REASON_CATEGORIES)
    label = models.CharField(max_length=200)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                "company", "category", Lower("label"), name="reasonoption_unique_label_ci"
            ),
            models.CheckConstraint(
                condition=Q(category__in=[c for c, _ in REASON_CATEGORIES]),
                name="reasonoption_category_valid",
            ),
        ]

    def __str__(self) -> str:
        return self.label


class Signatory(BaseModel, ActivationMixin, CompanyOwned):
    """Who signs an offer letter. Name and title are copied into the letter when it is made."""

    name = models.CharField(max_length=120)
    title = models.CharField(max_length=120)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                "company", Lower("name"), name="signatory_unique_company_name_ci"
            ),
        ]

    def __str__(self) -> str:
        return self.name
