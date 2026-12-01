"""Restore an encrypted backup into a database: ``restore_backup <file> --target-db <name>``."""

from django.core.management.base import BaseCommand, CommandError

from apps.ops.services import backup_crypto
from apps.ops.services.restore_backup import restore_backup


class Command(BaseCommand):
    help = (
        "Decrypt a backup and restore it into --target-db. The live database is refused unless "
        "--i-know is given; an existing database needs --replace."
    )

    def add_arguments(self, parser):
        parser.add_argument("file", help="path of the .dump.enc backup file")
        parser.add_argument("--target-db", required=True, help="database to create and fill")
        parser.add_argument("--i-know", action="store_true", help="allow the live database name")
        parser.add_argument("--replace", action="store_true", help="replace an existing database")

    def handle(self, *args, **options):
        try:
            result = restore_backup(
                options["file"],
                target_db=options["target_db"],
                i_know=options["i_know"],
                replace=options["replace"],
            )
        except backup_crypto.BackupError as exc:
            raise CommandError(str(exc)) from None
        self.stdout.write(
            f"Restored into '{result['target']}': {result['tables']} tables "
            f"in {result['seconds']} s"
        )
