"""Job posts (plan "Data model", CONTRACTS 5.1). State machine is ``apps.jobs.kernel``."""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from apps.applications.appendonly import AppendOnlyModel
from core.base_models import ActivationMixin, BaseModel, CompanyOwned


def default_rounds() -> list:
    return [{"no": 1, "name": "Interview"}]


JOB_STATES = ["draft", "in_review", "approved", "published", "paused", "closed", "archived"]
JOB_VISIBILITIES = ["public", "link_only", "internal"]
REVIEW_ACTIONS = [
    "submitted",
    "approved",
    "sent_back",
    "auto_returned",
    "published",
    "paused",
    "closed",
    "reopened",
    "archived",
]


class JobPost(BaseModel, ActivationMixin, CompanyOwned):
    """pii: none. ``status`` is active/inactive (ActivationMixin); the lifecycle is ``state``."""

    STATE_DRAFT = "draft"
    STATE_IN_REVIEW = "in_review"
    STATE_APPROVED = "approved"
    STATE_PUBLISHED = "published"
    STATE_PAUSED = "paused"
    STATE_CLOSED = "closed"
    STATE_ARCHIVED = "archived"
    STATE_CHOICES = [
        (STATE_DRAFT, "Draft"),
        (STATE_IN_REVIEW, "In review"),
        (STATE_APPROVED, "Approved"),
        (STATE_PUBLISHED, "Published"),
        (STATE_PAUSED, "Paused"),
        (STATE_CLOSED, "Closed"),
        (STATE_ARCHIVED, "Archived"),
    ]
    VISIBILITY_CHOICES = [
        ("public", "Public"),
        ("link_only", "Link only"),
        ("internal", "Internal"),
    ]

    # Unset only on a draft: a cloned post (F08) waits for the user to pick an approved requisition.
    requisition = models.ForeignKey(
        "requisitions.Requisition",
        null=True,
        blank=True,
        on_delete=models.RESTRICT,
        related_name="job_posts",
    )
    title = models.CharField(max_length=200)
    slug = models.SlugField(max_length=120)
    department = models.ForeignKey(
        "masters.Department", on_delete=models.RESTRICT, related_name="job_posts"
    )
    locations = models.ManyToManyField("masters.Location", blank=True, related_name="job_posts")
    employment_type = models.ForeignKey(
        "masters.EmploymentType",
        null=True,
        blank=True,
        on_delete=models.RESTRICT,
        related_name="job_posts",
    )
    exp_min_years = models.PositiveSmallIntegerField(default=0)  # D09
    exp_min_months = models.PositiveSmallIntegerField(default=0)
    exp_max_years = models.PositiveSmallIntegerField(null=True, blank=True)
    exp_max_months = models.PositiveSmallIntegerField(null=True, blank=True)
    openings = models.PositiveIntegerField(default=1)
    salary_min = models.PositiveBigIntegerField(null=True, blank=True)  # INR per annum
    salary_max = models.PositiveBigIntegerField(null=True, blank=True)
    show_salary = models.BooleanField(default=False)
    description = models.TextField(blank=True, default="")
    responsibilities = models.TextField(blank=True, default="")
    requirements = models.TextField(blank=True, default="")
    skills = models.JSONField(default=list, blank=True)
    hiring_manager = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.RESTRICT,
        related_name="managed_job_posts",
    )
    recruiters = models.ManyToManyField(
        settings.AUTH_USER_MODEL, blank=True, related_name="recruiting_job_posts"
    )
    panel = models.ManyToManyField(
        settings.AUTH_USER_MODEL, blank=True, related_name="panel_job_posts"
    )  # E08
    score_max = models.DecimalField(max_digits=5, decimal_places=1, default=10)
    rounds = models.JSONField(default=default_rounds)
    default_sender_id = models.UUIDField(null=True, blank=True)
    stage_template = models.ForeignKey(
        "stages.StageTemplate",
        null=True,
        blank=True,
        on_delete=models.RESTRICT,
        related_name="job_posts",
    )
    visibility = models.CharField(max_length=10, choices=VISIBILITY_CHOICES, default="public")
    one_application_per_email = models.BooleanField(default=True)
    confirmation_message = models.TextField(blank=True, default="")
    closing_at = models.DateTimeField(null=True, blank=True)
    state = models.CharField(
        max_length=12, choices=STATE_CHOICES, default=STATE_DRAFT, db_index=True
    )
    published_at = models.DateTimeField(null=True, blank=True)
    hired_count = models.PositiveIntegerField(default=0)

    class Meta:
        indexes = [models.Index(fields=["company", "state"], name="jobpost_company_state")]
        constraints = [
            models.UniqueConstraint(fields=["company", "slug"], name="jobpost_unique_company_slug"),
            models.CheckConstraint(condition=Q(openings__gt=0), name="jobpost_openings_gt0"),
            models.CheckConstraint(condition=Q(score_max__gt=0), name="jobpost_score_max_gt0"),
            models.CheckConstraint(
                condition=Q(exp_min_months__lte=11)
                & (Q(exp_max_months__isnull=True) | Q(exp_max_months__lte=11)),
                name="jobpost_exp_months_0_11",
            ),
            models.CheckConstraint(  # an upper bound has both years and months
                condition=(Q(exp_max_years__isnull=True) & Q(exp_max_months__isnull=True))
                | (Q(exp_max_years__isnull=False) & Q(exp_max_months__isnull=False)),
                name="jobpost_exp_max_both_or_none",
            ),
            models.CheckConstraint(
                condition=Q(exp_max_years__isnull=True)
                | Q(exp_max_years__gt=F("exp_min_years"))
                | Q(exp_max_years=F("exp_min_years"), exp_max_months__gte=F("exp_min_months")),
                name="jobpost_exp_max_gte_min",
            ),
            models.CheckConstraint(
                condition=Q(salary_min__isnull=True)
                | Q(salary_max__isnull=True)
                | Q(salary_min__lte=F("salary_max")),
                name="jobpost_salary_min_lte_max",
            ),
            models.CheckConstraint(condition=Q(state__in=JOB_STATES), name="jobpost_state_valid"),
            models.CheckConstraint(
                condition=Q(visibility__in=JOB_VISIBILITIES),
                name="jobpost_visibility_valid",
            ),
            models.CheckConstraint(  # only a draft (a fresh clone) may lack a requisition
                condition=~Q(state__in=["in_review", "approved", "published", "paused"])
                | Q(requisition__isnull=False),
                name="jobpost_live_has_requisition",
            ),
            models.CheckConstraint(  # a live post has been published at least once
                condition=~Q(state__in=["published", "paused"]) | Q(published_at__isnull=False),
                name="jobpost_published_has_date",
            ),
        ]

    def save(self, *args, **kwargs):
        self.title = (self.title or "").strip()
        self.slug = (self.slug or "").strip().lower()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.title


class JobReview(BaseModel, AppendOnlyModel):
    """Append-only review trail of a job post. pii: none."""

    ACTION_CHOICES = [
        ("submitted", "Submitted"),
        ("approved", "Approved"),
        ("sent_back", "Sent back"),
        ("auto_returned", "Returned to review"),
        ("published", "Published"),
        ("paused", "Paused"),
        ("closed", "Closed"),
        ("reopened", "Reopened"),
        ("archived", "Archived"),
    ]

    job_post = models.ForeignKey(JobPost, on_delete=models.RESTRICT, related_name="reviews")
    action = models.CharField(max_length=20, choices=ACTION_CHOICES)
    comment = models.TextField(blank=True, default="")
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.RESTRICT, related_name="+"
    )  # null = system (auto-close)

    class Meta:
        indexes = [models.Index(fields=["job_post", "created_at"], name="jobreview_job_created")]
        constraints = [
            models.CheckConstraint(
                condition=Q(action__in=REVIEW_ACTIONS),
                name="jobreview_action_valid",
            ),
            models.CheckConstraint(
                condition=~Q(action="sent_back") | ~Q(comment=""),
                name="jobreview_sent_back_has_comment",
            ),
        ]


class RehireDefaults(BaseModel, CompanyOwned):
    """What a job made from a rehire requisition starts with (v1.6, U57). One row per company,
    created on first read. Every value is only a starting point: the HR user can change it on the
    job. pii: none. The "no test set" default needs no column: no job gets a test set by itself."""

    stage_template = models.ForeignKey(
        "stages.StageTemplate", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    form_template = models.ForeignKey(  # kind must be "application" (checked by the service)
        "forms.FormTemplate", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    visibility = models.CharField(
        max_length=10, choices=JobPost.VISIBILITY_CHOICES, default="link_only"
    )

    class Meta:
        verbose_name_plural = "rehire defaults"
        constraints = [
            models.UniqueConstraint(fields=["company"], name="rehiredefaults_one_per_company"),
            models.CheckConstraint(
                condition=Q(visibility__in=JOB_VISIBILITIES), name="rehiredefaults_visibility_valid"
            ),
        ]
