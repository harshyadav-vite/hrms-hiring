"""Create the DRAFT placeholder offer letter for every company (I03). Idempotent: a company that
already has a draft seed is left alone, and nothing HR uploaded is ever changed."""

from __future__ import annotations

from django.core.management.base import BaseCommand

from apps.companies.models import Company
from apps.offers.services import seed_draft_template


class Command(BaseCommand):
    help = "Create one DRAFT offer letter template per company if it does not have one yet."

    def handle(self, *args, **options):
        for company in Company.objects.filter(status="active").order_by("slug"):
            template, created = seed_draft_template(company)
            state = "created" if created else "exists"
            self.stdout.write(f"{company.slug}: {state} ({template.name} v{template.version})")
