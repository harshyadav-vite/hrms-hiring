"""Creates the partitioned, append-only ``core_event`` table (A02).

The Django model (``core.models.Event``, ``managed = False``) only maps it. Triggers cannot be
bypassed by the application role because that role is the superuser (A02); the trigger is the
guarantee that nothing edits or deletes an event.
"""

from django.db import migrations

from core.event_partitions import ensure_partitions

CREATE_STATEMENTS = [
    """
CREATE TABLE core_event (
    id uuid NOT NULL,
    occurred_at timestamptz NOT NULL DEFAULT now(),
    company_id uuid NULL,
    actor_id uuid NULL,
    actor_label varchar(200) NOT NULL DEFAULT '',
    event_type varchar(120) NOT NULL,
    subject_type varchar(60) NOT NULL DEFAULT '',
    subject_id uuid NULL,
    payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    ip inet NULL,
    user_agent varchar(400) NOT NULL DEFAULT '',
    request_id varchar(64) NOT NULL DEFAULT '',
    session_id uuid NULL,
    source varchar(20) NOT NULL DEFAULT 'api',
    is_privileged boolean NOT NULL DEFAULT false,
    PRIMARY KEY (id, occurred_at)
) PARTITION BY RANGE (occurred_at)
""",
    "CREATE TABLE core_event_default PARTITION OF core_event DEFAULT",
    "CREATE INDEX core_event_subject_idx ON core_event (subject_type, subject_id, occurred_at DESC)",
    "CREATE INDEX core_event_company_idx ON core_event (company_id, occurred_at DESC)",
    "CREATE INDEX core_event_type_idx ON core_event (event_type, occurred_at DESC)",
    "CREATE INDEX core_event_actor_idx ON core_event (actor_id, occurred_at DESC)",
    "CREATE INDEX core_event_request_idx ON core_event (request_id)",
    """
CREATE FUNCTION core_event_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'core_event is append-only: % is not allowed', TG_OP;
END;
$$ LANGUAGE plpgsql
""",
    """
CREATE TRIGGER core_event_append_only
    BEFORE UPDATE OR DELETE ON core_event
    FOR EACH ROW EXECUTE FUNCTION core_event_append_only()
""",
]

DROP_STATEMENTS = [
    "DROP TRIGGER IF EXISTS core_event_append_only ON core_event",
    "DROP TABLE IF EXISTS core_event",
    "DROP FUNCTION IF EXISTS core_event_append_only()",
]


def create_initial_partitions(apps, schema_editor):
    ensure_partitions(months_ahead=2)  # current month + the next two


class Migration(migrations.Migration):
    dependencies = [("core", "0001_initial")]

    operations = [
        migrations.RunSQL(CREATE_STATEMENTS, reverse_sql=DROP_STATEMENTS),
        migrations.RunPython(create_initial_partitions, migrations.RunPython.noop),
    ]
