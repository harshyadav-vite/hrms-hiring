"""Interviews, panel decisions and the negotiated salary (plan "The panel interview and decision").

Decisions and salary entries are append-only chains: a change is a new row that ``supersedes`` the
old one and carries a reason; the row nobody supersedes counts (``latest_decision``). Services and
screens are U21 and U25.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.applications.appendonly import AppendOnlyModel
from core.base_models import BaseModel
from core.crypto import EncryptedTextField

MODES = ["in_person", "virtual"]
INTERVIEW_STATES = ["scheduled", "postponed", "cancelled", "completed"]
RESPONSES = ["awaiting", "confirmed", "declined"]
DECISIONS = ["qualified", "not_qualified", "on_hold"]
SALARY_BASES = ["per_month", "per_annum", "ctc_per_annum"]


class InterviewBatch(BaseModel):
    """One interview day for a round of a job (bulk scheduling, H04). ``created_by`` is on
    BaseModel."""

    MODE_CHOICES = [("in_person", "In person"), ("virtual", "Virtual")]

    job_post = models.ForeignKey(
        "jobs.JobPost", on_delete=models.RESTRICT, related_name="interview_batches"
    )
    round_no = models.PositiveSmallIntegerField(default=1)
    date = models.DateField()
    mode = models.CharField(max_length=10, choices=MODE_CHOICES, default="in_person")
    venue = models.CharField(max_length=300, blank=True, default="")
    meeting_url = models.URLField(max_length=500, blank=True, default="")  # H03: typed in

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(round_no__gte=1), name="interviewbatch_round_gte1"),
            models.CheckConstraint(condition=Q(mode__in=MODES), name="interviewbatch_mode_valid"),
        ]


class Interview(BaseModel):
    """One candidate's slot in a round. At most one live (not cancelled) interview per application
    and round: a reschedule changes the row (``sequence`` goes up for the .ics), a cancelled one is
    followed by a new row."""

    MODE_CHOICES = [("in_person", "In person"), ("virtual", "Virtual")]
    STATE_CHOICES = [
        ("scheduled", "Scheduled"),
        ("postponed", "Postponed"),
        ("cancelled", "Cancelled"),
        ("completed", "Completed"),
    ]
    RESPONSE_CHOICES = [
        ("awaiting", "Awaiting"),
        ("confirmed", "Confirmed"),
        ("declined", "Declined"),
    ]
    SOURCE_CHOICES = [("candidate", "Candidate"), ("staff", "Staff")]
    ATTENDANCE_CHOICES = [("present", "Present"), ("absent", "Absent")]

    application = models.ForeignKey(
        "applications.Application", on_delete=models.RESTRICT, related_name="interviews"
    )
    batch = models.ForeignKey(
        InterviewBatch,
        null=True,
        blank=True,
        on_delete=models.RESTRICT,
        related_name="interviews",
    )
    round_no = models.PositiveSmallIntegerField(default=1)
    starts_at = models.DateTimeField()
    duration_minutes = models.PositiveSmallIntegerField(default=30)
    mode = models.CharField(max_length=10, choices=MODE_CHOICES, default="in_person")
    venue = models.CharField(max_length=300, blank=True, default="")
    meeting_url = models.URLField(max_length=500, blank=True, default="")
    state = models.CharField(
        max_length=10, choices=STATE_CHOICES, default="scheduled", db_index=True
    )
    candidate_response = models.CharField(
        max_length=10, choices=RESPONSE_CHOICES, default="awaiting"
    )
    response_reason = models.TextField(blank=True, default="")
    responded_at = models.DateTimeField(null=True, blank=True)
    response_source = models.CharField(max_length=10, choices=SOURCE_CHOICES, null=True, blank=True)
    attendance = models.CharField(max_length=10, choices=ATTENDANCE_CHOICES, null=True, blank=True)
    invited_at = models.DateTimeField(null=True, blank=True)
    sequence = models.PositiveIntegerField(default=0)  # .ics SEQUENCE: +1 on every change
    # U21 additions: what the candidate is told, where the answer came from, who sent the mail.
    candidate_note = models.TextField(blank=True, default="")  # shown to the candidate
    responded_ip = models.GenericIPAddressField(null=True, blank=True)  # pii: ip (candidate answer)
    sender_id = models.UUIDField(null=True, blank=True)  # mailbox of the invitation (no FK)

    class Meta:
        indexes = [
            models.Index(fields=["application", "round_no"], name="interview_app_round"),
            models.Index(fields=["starts_at"], name="interview_starts_at"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["application", "round_no"],
                condition=~Q(state="cancelled"),
                name="interview_one_live_per_application_round",
            ),
            models.CheckConstraint(condition=Q(round_no__gte=1), name="interview_round_gte1"),
            models.CheckConstraint(
                condition=Q(duration_minutes__gt=0), name="interview_duration_gt0"
            ),
            models.CheckConstraint(condition=Q(mode__in=MODES), name="interview_mode_valid"),
            models.CheckConstraint(
                condition=Q(state__in=INTERVIEW_STATES), name="interview_state_valid"
            ),
            models.CheckConstraint(
                condition=Q(candidate_response__in=RESPONSES), name="interview_response_valid"
            ),
            models.CheckConstraint(
                condition=Q(response_source__isnull=True)
                | Q(response_source__in=["candidate", "staff"]),
                name="interview_response_source_valid",
            ),
            models.CheckConstraint(
                condition=Q(attendance__isnull=True) | Q(attendance__in=["present", "absent"]),
                name="interview_attendance_valid",
            ),
            models.CheckConstraint(  # an answer has a time and a source
                condition=Q(candidate_response="awaiting")
                | (Q(responded_at__isnull=False) & Q(response_source__isnull=False)),
                name="interview_answer_has_time_and_source",
            ),
        ]


class StatusLink(BaseModel):
    """The raw status-page token of an application, kept encrypted so that every interview email
    can carry the *same* working link (``Application`` stores only a hash; rotating the token for
    each email would kill the links in earlier emails). ``status_links.link_for`` rotates only when
    the stored copy no longer matches the application's current token."""

    application = models.OneToOneField(
        "applications.Application", on_delete=models.RESTRICT, related_name="status_link_copy"
    )
    token_enc = EncryptedTextField()  # pii: sensitive (bearer token)


class InterviewDecision(BaseModel, AppendOnlyModel):
    """The panel's outcome for a round. Score is required for every decision (plan).
    ``panel_present`` (at least one) is checked by the service. ``note`` is stored encrypted
    (team-only text)."""

    DECISION_CHOICES = [
        ("qualified", "Qualified"),
        ("not_qualified", "Not qualified"),
        ("on_hold", "On hold"),
    ]

    interview = models.ForeignKey(Interview, on_delete=models.RESTRICT, related_name="decisions")
    round_no = models.PositiveSmallIntegerField()
    decision = models.CharField(max_length=15, choices=DECISION_CHOICES)
    score = models.DecimalField(max_digits=6, decimal_places=1)  # NOT NULL, one decimal (H10)
    panel_present = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="+")  # H12
    note = EncryptedTextField(null=True, blank=True)  # pii: sensitive
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.RESTRICT, related_name="+"
    )
    change_reason = models.TextField(blank=True, default="")
    supersedes = models.OneToOneField(
        "self", null=True, blank=True, on_delete=models.RESTRICT, related_name="superseded_by"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(  # one chain per interview: no forks
                fields=["interview"],
                condition=Q(supersedes__isnull=True),
                name="interviewdecision_one_root",
            ),
            models.CheckConstraint(condition=Q(round_no__gte=1), name="interviewdecision_round"),
            models.CheckConstraint(
                condition=Q(decision__in=DECISIONS), name="interviewdecision_decision_valid"
            ),
            models.CheckConstraint(condition=Q(score__gte=0), name="interviewdecision_score_gte0"),
            models.CheckConstraint(  # a change needs a reason
                condition=Q(supersedes__isnull=True) | ~Q(change_reason=""),
                name="interviewdecision_change_has_reason",
            ),
        ]


class NegotiatedSalary(BaseModel, AppendOnlyModel):
    """Salary negotiated in the interview, forwarded by a panel member (H14). HR admin only.
    Amount and note are encrypted (``sensitive_pii``); never in the offer letter or any export."""

    BASIS_CHOICES = [
        ("per_month", "Per month"),
        ("per_annum", "Per annum"),
        ("ctc_per_annum", "CTC per annum"),
    ]

    application = models.ForeignKey(
        "applications.Application", on_delete=models.RESTRICT, related_name="negotiated_salaries"
    )
    interview = models.ForeignKey(
        Interview, on_delete=models.RESTRICT, related_name="negotiated_salaries"
    )
    amount_enc = EncryptedTextField()  # INR, as text; pii: sensitive_pii
    basis = models.CharField(max_length=15, choices=BASIS_CHOICES)
    note_enc = EncryptedTextField(null=True, blank=True)  # pii: sensitive_pii
    forwarded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.RESTRICT, related_name="+"
    )
    correction_reason = models.TextField(blank=True, default="")
    supersedes = models.OneToOneField(
        "self", null=True, blank=True, on_delete=models.RESTRICT, related_name="superseded_by"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["application"],
                condition=Q(supersedes__isnull=True),
                name="negotiatedsalary_one_root",
            ),
            models.CheckConstraint(
                condition=Q(basis__in=SALARY_BASES), name="negotiatedsalary_basis_valid"
            ),
            models.CheckConstraint(
                condition=Q(supersedes__isnull=True) | ~Q(correction_reason=""),
                name="negotiatedsalary_correction_has_reason",
            ),
        ]
