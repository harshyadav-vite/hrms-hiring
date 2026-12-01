"""``manage.py seed_employment_types [--company SLUG]``: the F06 list, per company, idempotent."""

from django.core.management.base import BaseCommand, CommandError

from apps.companies.models import Company
from apps.masters.services import seed_employment_types


class Command(BaseCommand):
    help = "Create Full-time, Part-time, Contract, Internship, Articleship and Trainee per company."

    def add_arguments(self, parser):
        parser.add_argument("--company", help="Company slug (default: every company)")

    def handle(self, *args, **options):
        companies = Company.objects.all()
        if options.get("company"):
            companies = companies.filter(slug=options["company"])
            if not companies.exists():
                raise CommandError("No company with that slug.")
        total = 0
        for company in companies:
            made = seed_employment_types(company)
            total += made
            self.stdout.write(f"{company.slug}: {made} created")
        self.stdout.write(self.style.SUCCESS(f"Employment types ready ({total} new)."))
