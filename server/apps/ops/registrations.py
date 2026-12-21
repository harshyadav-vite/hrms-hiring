"""Hooks that run when the ops app loads: the production configuration checks."""

from django.conf import settings
from django.core.checks import Error, Tags, Warning, register
from django.db import DatabaseError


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


def cors_origins_on_company_lists() -> list[str]:
    """Origins that are both an HRMS SPA origin (``CORS_ALLOWED_ORIGINS``) and on an active
    company's careers-site list. Those get credentialed answers on public paths (AS-285), which a
    careers site must never have. ``PUBLIC_URL`` itself is the app, so a company listing it is
    harmless."""
    from apps.companies.models import Company
    from core.middleware import origin_of

    own = origin_of(settings.PUBLIC_URL)
    spa = {o for o in map(origin_of, settings.CORS_ALLOWED_ORIGINS) if o and o != own}
    if not spa:
        return []
    found: set[str] = set()
    active = Company.objects.filter(status="active")
    for origins in active.values_list("allowed_origins", flat=True):
        found.update(o for o in map(origin_of, origins or []) if o in spa)
    return sorted(found)


@register(Tags.database)
def check_cors_lists_do_not_overlap(app_configs, databases=None, **kwargs):
    """CORS_ALLOWED_ORIGINS may hold only the HRMS SPA's own origins, never a careers site (an error
    in production, so the deploy's `migrate` stops; a warning elsewhere)."""
    try:
        overlap = cors_origins_on_company_lists()
    except DatabaseError:  # first migrate on an empty database: nothing to compare yet
        return []
    if not overlap:
        return []
    message = (
        "CORS_ALLOWED_ORIGINS holds origins that an active company also lists as a careers site: "
        f"{', '.join(overlap)}. These origins would read credentialed public answers. Keep "
        "CORS_ALLOWED_ORIGINS to the HRMS SPA's own origins, or remove them from the company's "
        "allowed origins."
    )
    if getattr(settings, "IS_PROD", False):
        return [Error(message, id="ops.E005")]
    return [Warning(message, id="ops.W001")]
