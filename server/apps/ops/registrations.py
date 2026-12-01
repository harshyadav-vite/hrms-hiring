"""Hooks that run when the ops app loads: the production configuration checks."""

from django.conf import settings
from django.core.checks import Error, register


@register()
def check_backup_configuration(app_configs, **kwargs):
    """In production, `manage.py migrate` (the deploy's first step) fails fast when backups could
    not run: a missing passphrase must not be discovered at 02:00."""
    if not getattr(settings, "IS_PROD", False):
        return []
    from apps.ops.services.backup_crypto import MIN_PASSPHRASE_LENGTH

    errors = []
    if len(settings.BACKUP_ENCRYPTION_PASSPHRASE or "") < MIN_PASSPHRASE_LENGTH:
        errors.append(
            Error(
                f"BACKUP_ENCRYPTION_PASSPHRASE must be set (at least {MIN_PASSPHRASE_LENGTH} "
                "characters) in production.",
                id="ops.E001",
            )
        )
    if not settings.BACKUP_DIR:
        errors.append(Error("BACKUP_DIR must be set in production.", id="ops.E002"))
    if not settings.PG_DUMP_PATH or not settings.PG_RESTORE_PATH:
        errors.append(
            Error("PG_DUMP_PATH and PG_RESTORE_PATH must be set in production.", id="ops.E003")
        )
    if settings.BACKUP_RETENTION_DAYS < 1:
        errors.append(Error("BACKUP_RETENTION_DAYS must be at least 1.", id="ops.E004"))
    return errors
