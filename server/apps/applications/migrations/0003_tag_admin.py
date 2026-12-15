"""Applicant tags admin (U56): status fields, ``merged_into``, case-insensitive unique names.

The data step runs before the constraint swap. Tags that differ only by case inside one company are
merged into the oldest one (by creation time, then id): the links of the others move over (a link
that would double an existing one is dropped), then the duplicate row is removed, because the new
constraint cannot hold two rows with the same lower-cased name. Each merge writes one
``applications.tag.merged`` event (system actor) naming the removed tag, so nothing is silent.
Reverse does not restore the removed rows; it only puts the old constraint back.
"""

import django.db.models.deletion
import django.db.models.functions.text
from django.conf import settings
from django.db import migrations, models
from django.db.models.functions import Lower


def merge_case_duplicates(apps, schema_editor):
    from core.models import Event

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

    for rows in groups.values():
        if len(rows) < 2:
            continue
        keeper, duplicates = rows[0], rows[1:]
        for dup in duplicates:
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
            Event.objects.using(db).create(
                company_id=keeper.company_id,
                actor_label="System",
                event_type="applications.tag.merged",
                subject_type="applications.tag",
                subject_id=keeper.pk,
                payload={
                    "sourceId": str(dup.pk),
                    "source": dup.name,
                    "target": keeper.name,
                    "moved": moved,
                    "dropped": dropped,
                    "reason": "Names that differ only by case were merged",
                },
                source="system",
            )
            dup.delete()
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
