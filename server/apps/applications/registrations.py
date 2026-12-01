"""Hooks into core registries (CONTRACTS 4.23). Imported by ``ApplicationsConfig.ready``.

* ``document_access`` for the files an applicant uploads with the form (resume and other file
  answers): staff see them with the application; printing needs ``applications.print``.
* ``history_subjects``: the generic history endpoint serves ``application`` to whoever may open the
  application.
"""

from __future__ import annotations

from django.core.exceptions import ValidationError

from core import registries


def _application_file_access(ctx, document, action: str) -> bool:
    from apps.applications.scoping import visible_applications
    from apps.applications.selectors import readable_applications

    if ctx is None or getattr(ctx, "company", None) is None:
        return False
    if document.company_id != ctx.company.pk:
        return False
    try:
        if action == "print":
            scoped = visible_applications(ctx, need="applications.print")
        else:
            scoped = readable_applications(ctx)
        return scoped.filter(pk=document.owner_id).exists()
    except (ValueError, TypeError, ValidationError):
        return False


def _can_view_application_history(ctx, subject_id) -> bool:
    from apps.applications.selectors import readable_applications

    try:
        return readable_applications(ctx).filter(pk=subject_id).exists()
    except (ValueError, TypeError, ValidationError):
        return False


registries.document_access.register("application.resume", _application_file_access)
registries.document_access.register("application.file", _application_file_access)
registries.history_subjects.register("application", _can_view_application_history)
