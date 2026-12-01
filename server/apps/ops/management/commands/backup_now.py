"""Take an encrypted backup right now (the nightly job's code path). Prints no secret."""

from django.core.management.base import BaseCommand, CommandError

from apps.ops.services import backup_crypto
from apps.ops.services.run_backup import run_backup
from core.jobs import tracked_job


class Command(BaseCommand):
    help = "Take one encrypted database backup into BACKUP_DIR now."

    def handle(self, *args, **options):
        try:
            result = tracked_job("ops.manual_backup")(run_backup)()
        except backup_crypto.BackupError as exc:
            raise CommandError(str(exc)) from None
        self.stdout.write(
            f"Backup {result['file']}: {result['bytes']:,} bytes, sha256 {result['sha256']}, "
            f"{result['seconds']} s, {result['deleted_old']} old file(s) removed"
        )
