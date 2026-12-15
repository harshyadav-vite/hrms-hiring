"""Create VDTC and Vite (E01, E02, C09). Idempotent: an existing company is never changed."""

from __future__ import annotations

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.companies.models import Company
from apps.companies.services.initialise import initialise_company
from core.tenancy import system_context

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

# What the install-time seed adds to a company: the F06 employment types, nothing else. The email
# templates and the DRAFT offer letter keep their own commands (seed_email_templates,
# seed_offer_templates), so the VDTC and Vite result is the same as before the initialiser existed.
SEED_OPTIONS: dict[str, dict] = {
    "masters": {
        "choices": [
            {"kind": "employment-types", "mode": "standard"},
            {"kind": "rejection-reasons", "mode": "empty"},
        ]
    },
    "stages": {"mode": "none"},
    "email_templates": {"mode": "none"},
    "offer_templates": {"mode": "none"},
}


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
            # Same routine as the New company wizard (F06 employment types), idempotent.
            initialise_company(
                company, options=SEED_OPTIONS, ctx=system_context(company, source="system")
            )
            out.append((row["slug"], created))
    return out


class Command(BaseCommand):
    help = "Create the VDTC and Vite companies if they do not exist (never overwrites edits)."

    def handle(self, *args, **options):
        for slug, created in seed_companies():
            self.stdout.write(f"{slug}: {'created' if created else 'exists'}")
