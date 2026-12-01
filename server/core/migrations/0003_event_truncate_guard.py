"""TRUNCATE is refused on the event log, on the parent, the DEFAULT partition and every month."""

from django.db import migrations

from core.event_partitions import PARENT, add_truncate_guard


def guard_all(apps, schema_editor):
    schema_editor.execute("SELECT 1")
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            "SELECT inhrelid::regclass::text FROM pg_inherits WHERE inhparent = %s::regclass",
            [PARENT],
        )
        children = [row[0] for row in cursor.fetchall()]
    for table in [PARENT, *children]:
        add_truncate_guard(table)


def unguard_all(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            "SELECT inhrelid::regclass::text FROM pg_inherits WHERE inhparent = %s::regclass",
            [PARENT],
        )
        children = [row[0] for row in cursor.fetchall()]
        for table in [PARENT, *children]:
            cursor.execute(f"DROP TRIGGER IF EXISTS core_event_no_truncate ON {table}")


class Migration(migrations.Migration):
    dependencies = [("core", "0002_event_log")]
    operations = [migrations.RunPython(guard_all, unguard_all)]
