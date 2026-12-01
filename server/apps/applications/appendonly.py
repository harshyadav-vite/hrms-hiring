"""Append-only rows (CONTRACTS 5.1: StageMove, JobReview, InterviewDecision, NegotiatedSalary,
AssessmentResult).

Two layers: the ORM refuses to update or delete (clear error for developers), and a PostgreSQL
trigger refuses UPDATE and DELETE from anything else, raw SQL included (the app connects as a
superuser, so a GRANT cannot protect the table). TRUNCATE is left alone so test databases can
still be flushed. Migrations add the trigger with ``append_only_operations(table)``.
"""

from __future__ import annotations

from django.db import migrations, models

from core.errors import StateNotAllowed

FUNCTION_SQL = """
CREATE OR REPLACE FUNCTION hrms_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION '% is append-only: % is not allowed', TG_TABLE_NAME, TG_OP
        USING ERRCODE = 'integrity_constraint_violation';
END;
$$ LANGUAGE plpgsql;
"""


def append_only_operations(table: str) -> list:
    """Migration operations that make ``table`` refuse UPDATE and DELETE."""
    trigger = f"{table}_append_only"
    return [
        migrations.RunSQL(FUNCTION_SQL, migrations.RunSQL.noop),
        migrations.RunSQL(
            f"CREATE TRIGGER {trigger} BEFORE UPDATE OR DELETE ON {table} "
            f"FOR EACH ROW EXECUTE FUNCTION hrms_append_only();",
            f"DROP TRIGGER IF EXISTS {trigger} ON {table};",
        ),
    ]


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
