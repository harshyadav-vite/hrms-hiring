"""Re-encrypt every ``Encrypted*`` column with the newest ``ENCRYPTION_KEYS`` key (CONTRACTS 4.10).

Safe to run repeatedly and while the app is running: each row is rewritten in its own small
transaction, in batches, using the raw ciphertext (plaintext never leaves the crypto module).
Records one ``JobRun`` (``core.rotate_encrypted_columns``).
"""

from __future__ import annotations

from django.apps import apps
from django.core.management.base import BaseCommand
from django.db import connection, transaction
from django.utils import timezone

from core.crypto import EncryptedJSONField, EncryptedTextField, reencrypt
from core.models import JobRun

BATCH = 500


def encrypted_columns():
    for model in apps.get_models():
        if not model._meta.managed:
            continue
        for field in model._meta.concrete_fields:
            if isinstance(field, (EncryptedTextField, EncryptedJSONField)):
                yield model, field


class Command(BaseCommand):
    help = "Re-encrypt all encrypted columns with the newest encryption key."

    def handle(self, *args, **options):
        run = JobRun.objects.create(
            name="core.rotate_encrypted_columns", started_at=timezone.now(), state="running"
        )
        counts: dict[str, int] = {}
        try:
            for model, field in encrypted_columns():
                label = f"{model._meta.label_lower}.{field.name}"
                counts[label] = self.rotate(model, field)
            run.state, run.counts = JobRun.STATE_OK, counts
        except Exception as exc:  # noqa: BLE001
            run.state, run.error, run.counts = JobRun.STATE_FAILED, type(exc).__name__, counts
            raise
        finally:
            run.finished_at = timezone.now()
            run.save()
        self.stdout.write(f"Re-encrypted: {counts}")

    def rotate(self, model, field) -> int:
        table = connection.ops.quote_name(model._meta.db_table)
        pk_col = connection.ops.quote_name(model._meta.pk.column)
        col = connection.ops.quote_name(field.column)
        total, last_pk = 0, None
        while True:
            with connection.cursor() as cursor:
                if last_pk is None:
                    cursor.execute(
                        f"SELECT {pk_col}, {col} FROM {table} WHERE {col} IS NOT NULL "  # noqa: S608
                        f"ORDER BY {pk_col} LIMIT %s",
                        [BATCH],
                    )
                else:
                    cursor.execute(
                        f"SELECT {pk_col}, {col} FROM {table} WHERE {col} IS NOT NULL "  # noqa: S608
                        f"AND {pk_col} > %s ORDER BY {pk_col} LIMIT %s",
                        [last_pk, BATCH],
                    )
                rows = cursor.fetchall()
            if not rows:
                return total
            with transaction.atomic(), connection.cursor() as cursor:
                for pk, token in rows:
                    cursor.execute(
                        f"UPDATE {table} SET {col} = %s WHERE {pk_col} = %s",  # noqa: S608
                        [reencrypt(bytes(token)), pk],
                    )
            total += len(rows)
            last_pk = rows[-1][0]
