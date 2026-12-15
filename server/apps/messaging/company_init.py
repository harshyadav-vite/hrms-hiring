"""Email templates for a new company: the standard wording, a copy from a company, or nothing.

Registered as the ``email_templates`` company initialiser. Options slice: ``{"mode": "standard" |
"copy" | "none", "source": "<slug>"}``; the default is ``standard``.

Copy: for every candidate email type the source's *active* version becomes version 1 of the new
company (as the source's HR admin edited it), then any type the source had no row for gets the
standard wording. Idempotent: a type that already has any version is left alone, like
``seed_templates``.
"""

from __future__ import annotations

from apps.companies.services.initialise import MODE_NONE, clean_mode, source_company
from apps.messaging.merge_fields import CANDIDATE_TYPES
from apps.messaging.models import EmailTemplate
from apps.messaging.services.templates import seed_templates
from core.events import record_event

MODES = ("standard", "copy", MODE_NONE)


def copy_templates(source, company, *, actor=None) -> dict:
    have = set(EmailTemplate.objects.filter(company=company).values_list("email_type", flat=True))
    created = skipped = 0
    active = EmailTemplate.objects.filter(
        company=source, active=True, email_type__in=CANDIDATE_TYPES
    ).order_by("email_type")
    for row in active:
        if row.email_type in have:
            skipped += 1
            continue
        EmailTemplate.objects.create(
            company=company,
            email_type=row.email_type,
            version=1,
            subject=row.subject,
            body_html=row.body_html,  # already sanitised when the source saved it
            active=True,
            created_by=actor,
            updated_by=actor,
        )
        created += 1
    return {"copied": created, "skipped": skipped}


def initialise(company, *, options: dict, ctx, request=None) -> dict:
    mode = clean_mode(options, "email_templates", MODES, "standard")
    summary: dict = {"mode": mode}
    if mode == MODE_NONE:
        return summary
    if mode == "copy":
        source = source_company(ctx, options, "email_templates")
        summary["source"] = source.slug
        summary.update(copy_templates(source, company, actor=ctx.actor))
    summary["standard"] = seed_templates(company, request=request)  # only types still missing
    record_event(
        event_type="companies.init.email_templates",
        actor=ctx.actor,
        company=company,
        subject=company,
        request=request,
        source=ctx.source if request is None else None,
        payload=summary,
    )
    return summary
