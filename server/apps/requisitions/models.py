"""Requisitions (F01, F02, D07). Workflow (services, endpoints) is U11."""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from core.base_models import BaseModel, CompanyOwned

REQ_STATES = ["draft", "submitted", "approved", "returned", "closed"]
# The one place the reasons are written down: the model, the constraint, the filter, the import,
# the services and the wire all read these.
_NEW_ROLE, _REPLACEMENT, _REHIRE = "new_role", "replacement", "rehire"
_REASON_CHOICES = [(_NEW_ROLE, "New role"), (_REPLACEMENT, "Replacement"), (_REHIRE, "Rehire")]
REQ_REASONS = [value for value, _label in _REASON_CHOICES]


class Requisition(BaseModel, CompanyOwned):
    """pii: none (business data; raised_by / decided_by are staff users)."""

    STATE_DRAFT = "draft"
    STATE_SUBMITTED = "submitted"
    STATE_APPROVED = "approved"
    STATE_RETURNED = "returned"
    STATE_CLOSED = "closed"
    STATE_CHOICES = [
        (STATE_DRAFT, "Draft"),
        (STATE_SUBMITTED, "Submitted"),
        (STATE_APPROVED, "Approved"),
        (STATE_RETURNED, "Returned"),
        (STATE_CLOSED, "Closed"),
    ]
    REASON_NEW_ROLE = _NEW_ROLE
    REASON_REPLACEMENT = _REPLACEMENT
    REASON_REHIRE = _REHIRE
    REASON_CHOICES = _REASON_CHOICES

    number = models.CharField(max_length=40, unique=True, null=True, blank=True)  # set at submit
    department = models.ForeignKey(
        "masters.Department", on_delete=models.RESTRICT, related_name="requisitions"
    )
    role_title = models.CharField(max_length=200)
    grade = models.CharField(max_length=60, blank=True, default="")
    openings = models.PositiveIntegerField(default=1)
    reason = models.CharField(max_length=20, choices=REASON_CHOICES, default=REASON_NEW_ROLE)
    replacing_whom = models.CharField(max_length=200, blank=True, default="")  # F01
    # Rehire only (v1.6 item 5a). Former employees are not users, so these are free text. Personal
    # data: internal screens and the audit trail only, never a public or candidate payload.
    former_employee_name = models.CharField(max_length=200, blank=True, default="")
    former_employee_id = models.CharField(max_length=40, blank=True, default="")
    justification = models.TextField(blank=True, default="")
    budget_min = models.PositiveBigIntegerField(null=True, blank=True)  # INR per annum
    budget_max = models.PositiveBigIntegerField(null=True, blank=True)
    target_joining = models.DateField(null=True, blank=True)
    state = models.CharField(
        max_length=12, choices=STATE_CHOICES, default=STATE_DRAFT, db_index=True
    )
    raised_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.RESTRICT, related_name="raised_requisitions"
    )
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.RESTRICT,
        related_name="decided_requisitions",
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.TextField(blank=True, default="")

    class Meta:
        indexes = [models.Index(fields=["company", "state"], name="requisition_company_state")]
        constraints = [
            models.CheckConstraint(condition=Q(openings__gt=0), name="requisition_openings_gt0"),
            models.CheckConstraint(
                condition=Q(budget_min__isnull=True)
                | Q(budget_max__isnull=True)
                | Q(budget_min__lte=F("budget_max")),
                name="requisition_budget_min_lte_max",
            ),
            models.CheckConstraint(  # F01
                condition=~Q(reason=_REPLACEMENT) | ~Q(replacing_whom=""),
                name="requisition_replacing_whom_required",
            ),
            models.CheckConstraint(  # v1.6: a rehire names the former employee
                condition=~Q(reason=_REHIRE)
                | (~Q(former_employee_name="") & ~Q(former_employee_id="")),
                name="requisition_rehire_has_former_employee",
            ),
            models.CheckConstraint(
                condition=Q(state__in=REQ_STATES), name="requisition_state_valid"
            ),
            models.CheckConstraint(
                condition=Q(reason__in=REQ_REASONS),
                name="requisition_reason_valid",
            ),
            models.CheckConstraint(  # the number is assigned when the requisition is submitted
                condition=Q(state="draft") | Q(number__isnull=False),
                name="requisition_number_after_draft",
            ),
            models.CheckConstraint(
                condition=Q(decided_at__isnull=True) | Q(decided_by__isnull=False),
                name="requisition_decision_has_decider",
            ),
        ]

    def save(self, *args, **kwargs):
        self.role_title = (self.role_title or "").strip()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.number or self.role_title
