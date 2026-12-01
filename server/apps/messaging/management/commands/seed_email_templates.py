"""``manage.py seed_email_templates [--company vdtc]``: draft wording for the ten candidate emails.

Idempotent: a type that already has a version (seeded or edited) is left alone, so running it
twice creates nothing new and never overwrites the HR admin's wording.
"""

from django.core.management.base import BaseCommand, CommandError

from apps.companies.models import Company
from apps.messaging.services.templates import seed_templates


class Command(BaseCommand):
    help = "Create version 1 of the ten candidate email templates for every company."

    def add_arguments(self, parser):
        parser.add_argument("--company", help="Only this company (slug).")

    def handle(self, *args, **options):
        companies = Company.objects.order_by("created_at")
        if options["company"]:
            companies = companies.filter(slug=options["company"])
            if not companies.exists():
                raise CommandError("There is no company with that slug.")
        total = 0
        for company in companies:
            created = seed_templates(company)
            total += created
            self.stdout.write(f"{company.slug}: {created} created")
        self.stdout.write(f"Done. {total} templates created.")
