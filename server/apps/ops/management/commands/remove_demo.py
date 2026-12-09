"""``manage.py remove_demo``: take the demo data out again (deactivate / close / archive; nothing
is deleted, the event log is untouched, non-demo rows are never touched). Dev only (L03)."""

from __future__ import annotations

from django.core.management.base import BaseCommand

from apps.ops.demo.remover import remove


class Command(BaseCommand):
    help = "Remove the demo data seeded by seed_demo (dev only; refused in prod)."

    def handle(self, *args, **options):
        report = remove()
        for what, n in sorted(report.removed.items()):
            self.stdout.write(f"  removed {n:>4}  {what}")
        for what, n in sorted(report.left.items()):
            self.stdout.write(f"  left    {n:>4}  {what} (no way to retire them; harmless)")
        self.stdout.write(f"Removed {sum(report.removed.values())} demo rows.")
