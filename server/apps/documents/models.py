"""Document checklists, requests to candidates and their submissions (plan "Documents").

Same JSON schema engine as forms (CONTRACTS section 7). Services and screens are U13 and U22.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower

from core.base_models import BaseModel, CompanyOwned

REQUEST_STATES = ["sent", "submitted", "sent_back", "verified", "cancelled"]
OPEN_REQUEST_STATES = ["sent", "submitted", "sent_back"]
SUBMISSION_STATES = ["waiting", "uploaded", "verified", "needs_reupload"]


class DocumentChecklist(BaseModel):
    """The hiring manager's upload sections for a job, versioned."""

    job_post = models.ForeignKey(
        "jobs.JobPost", on_delete=models.RESTRICT, related_name="checklists"
    )
    schema = models.JSONField(default=dict)
    version_no = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["job_post", "version_no"], name="documentchecklist_unique_version"
            ),
            models.CheckConstraint(
                condition=Q(version_no__gte=1), name="documentchecklist_version_gte1"
            ),
        ]


class ChecklistTemplate(BaseModel, CompanyOwned):
    name = models.CharField(max_length=200)
    schema = models.JSONField(default=dict)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                "company", Lower("name"), name="checklisttemplate_unique_name_ci"
            )
        ]

    def save(self, *args, **kwargs):
        self.name = (self.name or "").strip()
        super().save(*args, **kwargs)


class DocumentRequest(BaseModel):
    """A request sent to a candidate. One open request (sent, submitted, sent_back) per
    application, enforced by a partial unique index."""

    STATE_CHOICES = [
        ("sent", "Sent"),
        ("submitted", "Submitted"),
        ("sent_back", "Sent back"),
        ("verified", "Verified"),
        ("cancelled", "Cancelled"),
    ]

    application = models.ForeignKey(
        "applications.Application", on_delete=models.RESTRICT, related_name="document_requests"
    )
    snapshot = models.JSONField(default=dict)  # the checklist schema at the time of the request
    due_at = models.DateTimeField()
    sender_id = models.UUIDField(null=True, blank=True)  # the company sender used for the email
    state = models.CharField(max_length=12, choices=STATE_CHOICES, default="sent", db_index=True)
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.RESTRICT, related_name="+"
    )
    submitted_at = models.DateTimeField(null=True, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    sent_back_at = models.DateTimeField(null=True, blank=True)  # last "send back" email (U22)
    cancel_reason = models.TextField(blank=True, default="")  # H11: HR admin cancels, with a reason
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.RESTRICT, related_name="+"
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=~Q(state="cancelled")
                | (Q(cancelled_at__isnull=False) & ~Q(cancel_reason="")),
                name="documentrequest_cancelled_has_reason",
            ),
            models.UniqueConstraint(
                fields=["application"],
                condition=Q(state__in=OPEN_REQUEST_STATES),
                name="documentrequest_one_open_per_application",
            ),
            models.CheckConstraint(
                condition=Q(state__in=REQUEST_STATES), name="documentrequest_state_valid"
            ),
            models.CheckConstraint(
                condition=~Q(state="verified") | Q(verified_at__isnull=False),
                name="documentrequest_verified_has_date",
            ),
        ]


class DocumentSubmission(BaseModel):
    """One checklist item of a request: the uploaded files or the typed answer."""

    STATE_CHOICES = [
        ("waiting", "Waiting"),
        ("uploaded", "Uploaded"),
        ("verified", "Verified"),
        ("needs_reupload", "Needs re-upload"),
    ]

    request = models.ForeignKey(
        DocumentRequest, on_delete=models.RESTRICT, related_name="submissions"
    )
    item_id = models.CharField(max_length=60)
    documents = models.ManyToManyField("core.Document", blank=True, related_name="+")
    answer = models.JSONField(null=True, blank=True)  # for non-file items
    state = models.CharField(max_length=16, choices=STATE_CHOICES, default="waiting")
    reason = models.TextField(blank=True, default="")
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.RESTRICT, related_name="+"
    )
    verified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["request", "item_id"], name="documentsubmission_unique"
            ),
            models.CheckConstraint(
                condition=Q(state__in=SUBMISSION_STATES), name="documentsubmission_state_valid"
            ),
            models.CheckConstraint(
                condition=~Q(state="verified")
                | (Q(verified_at__isnull=False) & Q(verified_by__isnull=False)),
                name="documentsubmission_verified_has_who",
            ),
            models.CheckConstraint(
                condition=~Q(state="needs_reupload") | ~Q(reason=""),
                name="documentsubmission_reupload_has_reason",
            ),
        ]
