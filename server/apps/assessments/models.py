"""Physical test: the job's test set and each candidate's marks (plan "Interview day").

Never shown to candidates (CONTRACTS section 6). Services and screens are U14 and U26.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from apps.applications.appendonly import AppendOnlyModel
from core.base_models import BaseModel

FILE_KINDS = ["paper", "answer_key"]


class Assessment(BaseModel):
    """A version of a job's test set. ``locked`` once marks were entered against it."""

    job_post = models.ForeignKey(
        "jobs.JobPost", on_delete=models.RESTRICT, related_name="assessments"
    )
    version_no = models.PositiveIntegerField(default=1)
    max_marks = models.DecimalField(max_digits=6, decimal_places=1)
    pass_marks = models.DecimalField(max_digits=6, decimal_places=1, null=True, blank=True)
    instructions = models.TextField(blank=True, default="")
    locked = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["job_post", "version_no"], name="assessment_unique_version"
            ),
            models.CheckConstraint(condition=Q(version_no__gte=1), name="assessment_version_gte1"),
            models.CheckConstraint(condition=Q(max_marks__gt=0), name="assessment_max_marks_gt0"),
            models.CheckConstraint(
                condition=Q(pass_marks__isnull=True)
                | (Q(pass_marks__gte=0) & Q(pass_marks__lte=F("max_marks"))),
                name="assessment_pass_marks_in_range",
            ),
        ]


class AssessmentFile(BaseModel):
    """A paper (Set A, Set B) or an answer key. Answer keys: hiring manager and HR admin only."""

    KIND_CHOICES = [("paper", "Paper"), ("answer_key", "Answer key")]

    assessment = models.ForeignKey(Assessment, on_delete=models.RESTRICT, related_name="files")
    label = models.CharField(max_length=60)  # e.g. "Set A"
    kind = models.CharField(max_length=12, choices=KIND_CHOICES, default="paper")
    document = models.ForeignKey("core.Document", on_delete=models.RESTRICT, related_name="+")

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(kind__in=FILE_KINDS), name="assessmentfile_kind"),
        ]


class AssessmentResult(BaseModel, AppendOnlyModel):
    """A candidate's test result. Append-only: a correction is a new row that ``supersedes`` the
    old one and needs a reason; the row nobody supersedes is the one that counts."""

    application = models.ForeignKey(
        "applications.Application", on_delete=models.RESTRICT, related_name="assessment_results"
    )
    assessment = models.ForeignKey(Assessment, on_delete=models.RESTRICT, related_name="results")
    attended = models.BooleanField(default=True)
    marks = models.DecimalField(max_digits=6, decimal_places=1, null=True, blank=True)
    set_label = models.CharField(max_length=60, blank=True, default="")
    remark = models.TextField(blank=True, default="")
    entered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.RESTRICT, related_name="+"
    )
    correction_reason = models.TextField(blank=True, default="")
    supersedes = models.OneToOneField(
        "self", null=True, blank=True, on_delete=models.RESTRICT, related_name="superseded_by"
    )

    class Meta:
        indexes = [models.Index(fields=["application", "assessment"], name="assessresult_app")]
        constraints = [
            models.UniqueConstraint(  # one chain per candidate and test version: no forks
                fields=["application", "assessment"],
                condition=Q(supersedes__isnull=True),
                name="assessmentresult_one_root",
            ),
            models.CheckConstraint(
                condition=Q(marks__isnull=True) | Q(marks__gte=0),
                name="assessmentresult_marks_gte0",
            ),
            models.CheckConstraint(  # a no-show has no marks
                condition=Q(attended=True) | Q(marks__isnull=True),
                name="assessmentresult_absent_has_no_marks",
            ),
            models.CheckConstraint(
                condition=Q(supersedes__isnull=True) | ~Q(correction_reason=""),
                name="assessmentresult_correction_has_reason",
            ),
        ]
