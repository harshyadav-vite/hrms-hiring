"""Applicant tags admin (U56): status fields, ``merged_into``, case-insensitive unique names.

The data step runs before the constraint swap. Tags that differ only by case inside one company are
merged into the oldest one (by creation time, then id): the links of the others move over (a link
that would double an existing one is dropped). Nothing else is deleted: each duplicate stays as an
inactive row with ``merged_into`` set to the oldest tag and a suffix on its name ("keen (merged 2)"),
so old events and saved ``?tags=<id>`` filters still resolve and the new constraint holds. Each
merge writes one ``applications.tag.merged`` event (system actor). The event is inserted with
plain SQL (id from the time-ordered ``uuid7``) because the append-only ``core_event`` table is not part of the migration state.
Reverse does not undo the merge; it only puts the old constraint back.
"""

import json

import django.db.models.deletion
import django.db.models.functions.text
from django.conf import settings
from django.db import migrations, models
from django.db.models import Value
from django.db.models.functions import Lower
from django.utils import timezone

from core.ids import uuid7

MAX_NAME = 60


def _merged_name(Tag, db, company_id, name: str, number: int) -> str:
    """The first "name (merged N)" no tag of the company holds, judged by PostgreSQL's lower() like
    the constraint (Python's lower() can disagree for some non-ASCII letters)."""
    while True:
        suffix = f" (merged {number})"
        candidate = name[: MAX_NAME - len(suffix)].rstrip() + suffix
        clash = (
            Tag.objects.using(db)
            .annotate(lowered=Lower("name"))
            .filter(company_id=company_id, lowered=Lower(Value(candidate)))
            .exists()
        )
        if not clash:
            return candidate
        number += 1


def _write_event(schema_editor, keeper, dup, moved, dropped, renamed_to):
    payload = {
        "sourceId": str(dup.pk),
        "source": dup.name,
        "renamedTo": renamed_to,
        "target": keeper.name,
        "moved": moved,
        "dropped": dropped,
        "reason": "Names that differ only by case were merged",
    }
    schema_editor.execute(
        "INSERT INTO core_event (id, occurred_at, company_id, actor_label, event_type,"
        " subject_type, subject_id, payload, source)"
        " VALUES (%s, now(), %s, 'System', 'applications.tag.merged',"
        " 'applications.tag', %s, %s::jsonb, 'system')",
        [str(uuid7()), str(keeper.company_id), str(keeper.pk), json.dumps(payload)],
    )


def merge_case_duplicates(apps, schema_editor):
    Tag = apps.get_model("applications", "Tag")
    ApplicationTag = apps.get_model("applications", "ApplicationTag")
    db = schema_editor.connection.alias

    groups: dict[tuple, list] = {}
    for tag in (
        Tag.objects.using(db)
        .annotate(lowered=Lower("name"))
        .order_by("company_id", "lowered", "created_at", "id")
    ):
        groups.setdefault((tag.company_id, tag.lowered), []).append(tag)

    for (company_id, _lowered), rows in groups.items():
        if len(rows) < 2:
            continue
        keeper, duplicates = rows[0], rows[1:]
        for number, dup in enumerate(duplicates, start=2):
            have = set(
                ApplicationTag.objects.using(db)
                .filter(tag_id=keeper.pk)
                .values_list("application_id", flat=True)
            )
            moved = dropped = 0
            for link in ApplicationTag.objects.using(db).filter(tag_id=dup.pk):
                if link.application_id in have:
                    link.delete()
                    dropped += 1
                else:
                    link.tag_id = keeper.pk
                    link.save(update_fields=["tag"])
                    have.add(link.application_id)
                    moved += 1
            original = dup.name
            new_name = _merged_name(Tag, db, company_id, original, number)
            Tag.objects.using(db).filter(pk=dup.pk).update(
                name=new_name,
                status="inactive",
                merged_into_id=keeper.pk,
                deactivated_at=timezone.now(),
                deactivation_reason=f"Merged into {keeper.name}",
            )
            _write_event(schema_editor, keeper, dup, moved, dropped, new_name)
    # Flush the deferred foreign-key checks so the constraint swap below can alter the table.
    schema_editor.execute("SET CONSTRAINTS ALL IMMEDIATE")
    schema_editor.execute("SET CONSTRAINTS ALL DEFERRED")


class Migration(migrations.Migration):

    dependencies = [
        ('applications', '0002_status_token_enc'),
        ('companies', '0004_sender_address'),
        ('core', '0002_event_log'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='tag',
            name='deactivated_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='tag',
            name='deactivated_by',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.RESTRICT, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='tag',
            name='deactivation_reason',
            field=models.TextField(blank=True, default=''),
        ),
        migrations.AddField(
            model_name='tag',
            name='merged_into',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.RESTRICT, related_name='merged_from', to='applications.tag'),
        ),
        migrations.AddField(
            model_name='tag',
            name='status',
            field=models.CharField(choices=[('active', 'Active'), ('inactive', 'Inactive')], db_index=True, default='active', max_length=10),
        ),
        migrations.RunPython(merge_case_duplicates, migrations.RunPython.noop),
        migrations.RemoveConstraint(
            model_name='tag',
            name='tag_unique_name',
        ),
        migrations.AddConstraint(
            model_name='tag',
            constraint=models.UniqueConstraint(django.db.models.functions.text.Lower('name'), models.F('company'), name='tag_unique_name_ci'),
        ),
        migrations.AddConstraint(
            model_name='tag',
            constraint=models.CheckConstraint(condition=models.Q(('merged_into', models.F('id')), _negated=True), name='tag_not_merged_into_itself'),
        ),
    ]
