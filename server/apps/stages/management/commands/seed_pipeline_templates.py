"""Create the "Standard pipeline" and "Workman onboarding pipeline" templates in every active
company (or one, with ``--company <slug>``). Backend only: the template screen cannot add steps
after Hired. Idempotent."""

from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from apps.companies.models import Company
from apps.stages.services.templates import seed_pipeline_pair
from core.tenancy import system_context


class Command(BaseCommand):
    help = 'Create "Standard pipeline" and "Workman onboarding pipeline" (step after Hired, stub).'

    def add_arguments(self, parser):
        parser.add_argument("--company", help="Only this company (its slug).")

    def handle(self, *args, **options):
        companies = Company.objects.filter(status="active").order_by("slug")
        if options.get("company"):
            companies = companies.filter(slug=options["company"])
            if not companies.exists():
                raise CommandError(f"No active company with the slug {options['company']!r}.")
        for company in companies:
            pair = seed_pipeline_pair(system_context(company, source="system"))
            for template, created in pair:
                state = "created" if created else "exists"
                self.stdout.write(f"{company.slug}: {state} ({template.name})")
