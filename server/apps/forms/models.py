"""Forms: draft schema, immutable versions, templates (CONTRACTS 5.1, 7). Engine is U07."""

from __future__ import annotations

from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone

from core.base_models import BaseModel, CompanyOwned


class Form(BaseModel):
    """The application form of one job post. pii: none (schema only)."""

    job_post = models.OneToOneField("jobs.JobPost", on_delete=models.RESTRICT, related_name="form")
    draft_schema = models.JSONField(default=dict, blank=True)


class FormVersion(BaseModel):
    """A published copy of the schema. Once ``used`` (an application was submitted against it) the
    row can no longer change or be deleted: a database trigger enforces it (inline in the
    initial migration). pii: none."""

    form = models.ForeignKey(Form, on_delete=models.RESTRICT, related_name="versions")
    version_no = models.PositiveIntegerField()
    schema = models.JSONField()
    published_at = models.DateTimeField(default=timezone.now)
    used = models.BooleanField(default=False)

    @classmethod
    def mark_used(cls, pk) -> None:
        """Freeze a version: called when the first application is submitted against it."""
        cls.objects.filter(pk=pk, used=False).update(used=True)

    class Meta:
        ordering = ["version_no"]
        constraints = [
            models.UniqueConstraint(fields=["form", "version_no"], name="formversion_unique_no"),
            models.CheckConstraint(condition=Q(version_no__gte=1), name="formversion_no_gte1"),
        ]


class FormTemplate(BaseModel, CompanyOwned):
    """Reusable form or checklist schema. pii: none."""

    KIND_CHOICES = [("application", "Application"), ("checklist", "Checklist")]

    name = models.CharField(max_length=200)
    kind = models.CharField(max_length=12, choices=KIND_CHOICES, default="application")
    schema = models.JSONField(default=dict)

    class Meta:
        constraints = [
            # Names are compared ignoring capitals: two people saving "Standard" and "standard"
            # at once cannot both win (the service pre-checks for a friendly message).
            models.UniqueConstraint(
                "company", "kind", Lower("name"), name="formtemplate_unique_name_ci"
            ),
            models.CheckConstraint(
                condition=Q(kind__in=["application", "checklist"]), name="formtemplate_kind_valid"
            ),
        ]

    def save(self, *args, **kwargs):
        self.name = (self.name or "").strip()
        super().save(*args, **kwargs)
