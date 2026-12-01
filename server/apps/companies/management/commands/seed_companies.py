"""Create VDTC and Vite (E01, E02, C09). Idempotent: an existing company is never changed."""

from __future__ import annotations

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.companies.models import Company
from apps.masters.services import seed_employment_types

SEED = (
    {
        "slug": "vdtc",
        "code": "VDTC",
        "name": "V. D. Tiwari & Co.",
        "legal_name": "V. D. Tiwari & Co.",
        "domain": "vdtc.co.in",
        "origins": ["https://vdtc.co.in", "https://www.vdtc.co.in"],
    },
    {
        "slug": "vite",
        "code": "VITE",
        "name": "Vite Knowledge Pvt. Ltd.",
        "legal_name": "Vite Knowledge Pvt. Ltd.",
        "domain": "vite.co.in",
        "origins": ["https://vite.co.in", "https://www.vite.co.in"],
    },
)
PLACEHOLDER_ADDRESS = "Registered address to be entered in Company settings."


def seed_companies() -> list[tuple[str, bool]]:
    """Returns ``[(slug, created)]``. Looks up by slug; values are set on create only."""
    out = []
    with transaction.atomic():
        for row in SEED:
            company, created = Company.objects.get_or_create(
                slug=row["slug"],
                defaults={
                    "code": row["code"],
                    "name": row["name"],
                    "legal_name": row["legal_name"],
                    "address": PLACEHOLDER_ADDRESS,
                    "allowed_email_domains": [row["domain"]],
                    "allowed_origins": row["origins"],
                    # brand_tokens default = AS-17 tokens (E02: Vite uses VDTC branding)
                },
            )
            seed_employment_types(company)  # F06, idempotent
            out.append((row["slug"], created))
    return out


class Command(BaseCommand):
    help = "Create the VDTC and Vite companies if they do not exist (never overwrites edits)."

    def handle(self, *args, **options):
        for slug, created in seed_companies():
            self.stdout.write(f"{slug}: {'created' if created else 'exists'}")
