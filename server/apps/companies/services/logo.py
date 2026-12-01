"""Company logo: png or jpg up to 1 MB, stored through ``core.storage`` (C1)."""

from __future__ import annotations

from django.db import transaction

from apps.companies.models import Company
from core import storage
from core.errors import ValidationFailed
from core.events import record_event

LOGO_OWNER = "company.logo"
LOGO_MAX_BYTES = 1024 * 1024
LOGO_KINDS = {"png", "jpg"}


def set_logo(*, ctx, upload, request=None) -> Company:
    if upload is None:
        raise ValidationFailed(
            "Choose a logo file.", field_errors={"file": ["Choose a logo file."]}
        )
    data = upload.read(LOGO_MAX_BYTES + 1)
    document = storage.put_file(
        data=data,
        filename=upload.name or "logo",
        allowed=set(LOGO_KINDS),
        max_bytes=LOGO_MAX_BYTES,
        owner_type=LOGO_OWNER,
        owner_id=ctx.company.pk,
        company=ctx.company,
        kind="logo",
        actor=ctx.actor,
        request=request,
    )
    with transaction.atomic():
        company = Company.objects.select_for_update().get(pk=ctx.company.pk)
        previous = company.logo_id
        company.logo = document
        company.updated_by = ctx.actor
        company.save()
        record_event(
            event_type="companies.logo.updated",
            company=company,
            subject=company,
            request=request,
            payload={
                "before": {"logo": str(previous) if previous else None},
                "after": {"logo": str(document.pk)},
            },
        )
    return company


def remove_logo(*, ctx, request=None) -> Company:
    with transaction.atomic():
        company = Company.objects.select_for_update().get(pk=ctx.company.pk)
        if company.logo_id is None:
            return company
        previous = company.logo_id
        company.logo = None
        company.updated_by = ctx.actor
        company.save()
        record_event(
            event_type="companies.logo.removed",
            company=company,
            subject=company,
            request=request,
            payload={"before": {"logo": str(previous)}, "after": {"logo": None}},
        )
        return company
