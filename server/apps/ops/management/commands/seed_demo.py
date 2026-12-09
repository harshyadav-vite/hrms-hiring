"""``manage.py seed_demo [--company vdtc|vite|all] [--size small|normal]``: demo data for both
companies, made through the apps' services. Dev only (L03); safe to run twice."""

from __future__ import annotations

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from apps.ops.demo.seeder import DEFAULT_LOGINS, ORDER, SIZES, seed


class Command(BaseCommand):
    help = "Create demo data for VDTC and Vite through the services (dev only; refused in prod)."

    def add_arguments(self, parser):
        parser.add_argument("--company", choices=[*ORDER, "all"], default="all")
        parser.add_argument("--size", choices=SIZES, default="normal")
        parser.add_argument(
            "--logins-file",
            default=str(DEFAULT_LOGINS),
            help="Where to write the demo logins (git-ignored folder). Use '-' for no file.",
        )

    def handle(self, *args, **options):
        companies = list(ORDER) if options["company"] == "all" else [options["company"]]
        path = None if options["logins_file"] == "-" else Path(options["logins_file"])
        try:
            tally = seed(companies, options["size"], logins_path=path)
        except CommandError:
            raise
        for slug in tally.companies():
            self.stdout.write(f"== {slug}")
            for what, created, existing in tally.rows(slug):
                self.stdout.write(f"  {what:<20} created {created}, existing {existing}")
        self.stdout.write(f"created {tally.total_created()}, existing {tally.total_existing()}")
        if path is not None:
            self.stdout.write(f"Demo logins written to {path} (git-ignored).")
