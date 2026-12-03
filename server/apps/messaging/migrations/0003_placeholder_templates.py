"""Company templates become plain placeholders (no template language).

Every active template that is not "HTML plus known ``{{ name }}`` placeholders" (the first seeds
used template tags and loops) is replaced by the new seed wording for its type as the next
version. The old version stays in the history, inactive, so nothing is lost. Dev data only.
"""

from django.db import migrations


def convert(apps, schema_editor):
    from apps.messaging import placeholders
    from apps.messaging.seeds import SEEDS
    from apps.messaging.templating import check_source

    EmailTemplate = apps.get_model("messaging", "EmailTemplate")
    for row in EmailTemplate.objects.filter(active=True).order_by("company_id", "email_type"):
        if row.email_type not in SEEDS:
            continue
        bad = placeholders.find_problem(
            row.subject, row.email_type, subject=True
        ) or placeholders.find_problem(row.body_html, row.email_type)
        if not bad:
            continue
        subject, body = SEEDS[row.email_type]
        checked = check_source(row.email_type, subject, body)
        latest = (
            EmailTemplate.objects.filter(company_id=row.company_id, email_type=row.email_type)
            .order_by("-version")
            .first()
        )
        EmailTemplate.objects.filter(company_id=row.company_id, email_type=row.email_type).update(
            active=False
        )
        EmailTemplate.objects.create(
            company_id=row.company_id,
            email_type=row.email_type,
            version=latest.version + 1,
            subject=checked.subject,
            body_html=checked.body_html,
            active=True,
        )


class Migration(migrations.Migration):
    dependencies = [("messaging", "0002_webhook_receipt")]
    operations = [migrations.RunPython(convert, migrations.RunPython.noop)]
