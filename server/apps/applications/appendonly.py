"""Append-only rows (CONTRACTS 5.1: StageMove, JobReview, InterviewDecision, NegotiatedSalary,
AssessmentResult).

Two layers: the ORM refuses to update or delete (clear error for developers), and PostgreSQL
triggers refuse UPDATE, DELETE and TRUNCATE from anything else, raw SQL included (the app connects
as a superuser, so a GRANT cannot protect the table). The triggers are written inline in each
app's initial migration. TRUNCATE is allowed only when the session sets ``hrms.allow_truncate`` to
``on``: the test harness does, so pytest can flush; production never does.
"""

from __future__ import annotations

from django.db import models

from core.errors import StateNotAllowed


class AppendOnlyQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise StateNotAllowed("These records are append-only.", code="APPEND_ONLY")

    def bulk_update(self, objs, fields, batch_size=None):
        raise StateNotAllowed("These records are append-only.", code="APPEND_ONLY")

    def delete(self):
        raise StateNotAllowed("These records are append-only.", code="APPEND_ONLY")


class AppendOnlyModel(models.Model):
    """Abstract: rows can be inserted, never changed or removed."""

    objects = AppendOnlyQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise StateNotAllowed(
                f"{type(self).__name__} records are append-only.", code="APPEND_ONLY"
            )
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise StateNotAllowed(f"{type(self).__name__} records are append-only.", code="APPEND_ONLY")
