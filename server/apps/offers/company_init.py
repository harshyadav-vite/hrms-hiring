"""Offer letter templates for a new company: the fresh DRAFT placeholder, a copy, or nothing.

Registered as the ``offer_templates`` company initialiser. Options slice: ``{"mode": "standard" |
"copy" | "none", "source": "<slug>"}``; the default is ``standard`` (the DRAFT seed of I03).

Copy: the *latest version* of every template name of the source becomes version 1 of the same name
in the new company (the file is stored again under the new company; it is vetted like any upload),
keeping the DRAFT flag. A name the new company already has is skipped, so a second run adds
nothing. A source without templates leaves the new company on the fresh DRAFT seed.
"""

from __future__ import annotations

from django.db.models import Max

from apps.companies.services.initialise import MODE_NONE, clean_mode, source_company
from apps.offers import services
from apps.offers.models import OfferTemplate
from core import storage
from core.events import record_event

MODES = ("standard", "copy", MODE_NONE)


def copy_templates(source, company, *, actor=None, request=None) -> dict:
    mine = {
        n.lower()
        for n in OfferTemplate.objects.filter(company=company).values_list("name", flat=True)
    }
    created = skipped = 0
    newest = OfferTemplate.objects.filter(company=source).values("name").annotate(v=Max("version"))
    for row in sorted(newest, key=lambda r: r["name"].lower()):
        if row["name"].lower() in mine:
            skipped += 1
            continue
        latest = OfferTemplate.objects.select_related("document").get(
            company=source, name=row["name"], version=row["v"]
        )
        services._store_template(
            company=company,
            name=latest.name,
            data=storage.read_bytes(latest.document),
            filename=latest.document.original_filename or "offer-letter.docx",
            actor=actor,
            request=request,
            is_draft_seed=latest.is_draft_seed,
        )
        mine.add(row["name"].lower())
        created += 1
    return {"copied": created, "skipped": skipped}


def initialise(company, *, options: dict, ctx, request=None) -> dict:
    mode = clean_mode(options, "offer_templates", MODES, "standard")
    summary: dict = {"mode": mode}
    if mode == MODE_NONE:
        return summary
    if mode == "copy":
        source = source_company(ctx, options, "offer_templates")
        summary["source"] = source.slug
        summary.update(copy_templates(source, company, actor=ctx.actor, request=request))
    if mode == "standard" or not OfferTemplate.objects.filter(company=company).exists():
        _, made = services.seed_draft_template(company)
        summary["standard"] = int(made)
    record_event(
        event_type="companies.init.offer_templates",
        actor=ctx.actor,
        company=company,
        subject=company,
        request=request,
        source=ctx.source if request is None else None,
        payload=summary,
    )
    return summary
