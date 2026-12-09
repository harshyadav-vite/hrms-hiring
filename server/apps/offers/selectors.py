"""Reads of offer templates (staff only) and the cross-unit selector ``job_offer_template``."""

from __future__ import annotations

from typing import Any

from django.db.models import Count, Exists, OuterRef, QuerySet, Subquery

from apps.offers import merge_fields
from apps.offers.models import JobOfferTemplate, OfferLetter, OfferTemplate
from core.base_models import json_safe
from core.filters import BoolFilter, FilterSpec

FILTER_SPEC = FilterSpec(
    fields={
        "isDraftSeed": BoolFilter("is_draft_seed"),
        "salaryCheckPassed": BoolFilter("salary_check_passed"),
    },
    search=("name",),
    sort={"name": "name", "version": "version", "createdAt": "created_at"},
    default_sort="name",
)


def latest_version(template: OfferTemplate) -> OfferTemplate | None:
    """The newest version of the template's name (ignoring case) in its company."""
    return (
        OfferTemplate.objects.filter(company_id=template.company_id, name__iexact=template.name)
        .order_by("-version")
        .first()
    )


def job_offer_template(job) -> OfferTemplate | None:
    """The template to make this job's offers from: the latest version of the name chosen in
    tab 6, provided it passed the salary check. None when nothing usable is chosen
    (``OFFER_TEMPLATE_MISSING``)."""
    choice = JobOfferTemplate.objects.filter(job_post=job).select_related("template").first()
    if choice is None:
        return None
    newest = latest_version(choice.template)
    return newest if newest is not None and newest.salary_check_passed else None


def templates_for(company, *, all_versions: bool = False) -> QuerySet[OfferTemplate]:
    """The company's templates: the latest version of each name, or every version."""
    qs = OfferTemplate.objects.filter(company=company).select_related("document")
    if not all_versions:
        newer = OfferTemplate.objects.filter(
            company_id=OuterRef("company_id"),
            name__iexact=OuterRef("name"),
            version__gt=OuterRef("version"),
        )
        qs = qs.annotate(has_newer=Exists(newer)).filter(has_newer=False)
    same_name = (
        OfferTemplate.objects.filter(
            company_id=OuterRef("company_id"), name__iexact=OuterRef("name")
        )
        .values("company_id")
        .annotate(n=Count("pk"))
        .values("n")
    )
    return qs.annotate(version_count=Subquery(same_name))


def template_payload(template: OfferTemplate, *, with_versions: bool = False) -> dict[str, Any]:
    document = template.document
    count = getattr(template, "version_count", None)
    payload: dict[str, Any] = {
        "id": str(template.pk),
        "name": template.name,
        "version": template.version,
        "versionCount": count if count is not None else 1,
        "isDraftSeed": template.is_draft_seed,
        "salaryCheckPassed": template.salary_check_passed,
        "mergeFields": list(template.merge_fields or []),
        "documentId": str(document.pk),
        "fileName": document.original_filename,
        "sizeBytes": document.size_bytes,
        "createdAt": json_safe(template.created_at),
        "updatedAt": json_safe(template.updated_at),
    }
    if with_versions:
        rows = OfferTemplate.objects.filter(
            company_id=template.company_id, name__iexact=template.name
        ).order_by("-version")
        payload["versions"] = [
            {
                "id": str(v.pk),
                "version": v.version,
                "isDraftSeed": v.is_draft_seed,
                "salaryCheckPassed": v.salary_check_passed,
                "createdAt": json_safe(v.created_at),
            }
            for v in rows
        ]
        payload["versionCount"] = len(payload["versions"])
    return payload


def fields_help() -> list[dict[str, str]]:
    return [
        {"name": n, "description": merge_fields.DESCRIPTIONS[n]} for n in merge_fields.MERGE_FIELDS
    ]


def job_template_payload(job) -> dict[str, Any]:
    """Tab 6: the chosen template and what letters would actually use."""
    choice = JobOfferTemplate.objects.filter(job_post=job).select_related("template").first()
    if choice is None:
        return {"template": None, "effective": None}
    effective = job_offer_template(job)
    return {
        "template": template_payload(choice.template),
        "effective": template_payload(effective) if effective is not None else None,
    }


# --- letters (U27) ------------------------------------------------------------------------------


def _today_ist():
    from core.sequences import ist_today

    return ist_today()


def is_overdue(letter: OfferLetter, today=None) -> bool:
    """Accept-by has passed and the candidate has not answered (I05). A flag for staff only: the
    candidate can still respond, and nothing happens automatically."""
    return letter.state == "released" and letter.accept_by < (today or _today_ist())


def letters_for(application_id) -> QuerySet[OfferLetter]:
    """Every letter of the application, newest first (the chain: revised, withdrawn, answered)."""
    return (
        OfferLetter.objects.filter(application_id=application_id)
        .select_related("released_by", "template")
        .order_by("-created_at", "-id")
    )


def current_letter(application_id) -> OfferLetter | None:
    """The letter that stands: the released or answered one; else the newest withdrawn."""
    letters = list(letters_for(application_id)[:20])
    for wanted in (("released", "accepted", "declined"), ("withdrawn",)):
        for letter in letters:
            if letter.state in wanted:
                return letter
    return None


def letter_payload(letter: OfferLetter, *, today=None) -> dict[str, Any]:
    """Staff view of one letter. No IP, no salary; the candidate's typed name is shown because
    the manager needs to see who accepted."""
    released_by = letter.released_by
    return {
        "id": str(letter.pk),
        "reference_no": letter.reference_no,
        "state": letter.state,
        "designation": letter.designation,
        "joining_date": letter.joining_date,
        "accept_by": letter.accept_by,
        "overdue": is_overdue(letter, today),
        "released_at": letter.released_at,
        "released_by_name": getattr(released_by, "full_name", "") or "",
        "document_id": str(letter.pdf_id),
        "template_name": letter.template.name,
        "template_version": letter.template.version,
        "supersedes_id": str(letter.supersedes_id) if letter.supersedes_id else None,
        "revise_reason": letter.revise_reason,
        "withdraw_reason": letter.withdraw_reason,
        "withdrawn_at": letter.withdrawn_at,
        "responded_at": letter.responded_at,
        "response_reason": letter.response_reason,
        "accepted_name": letter.accepted_name,
    }


def offer_summary(application) -> dict[str, Any]:
    """The drawer's one-glance summary of the offer (CONTRACTS section U27). Staff only; salary
    is never part of it."""
    today = _today_ist()
    letter = current_letter(application.pk)
    count = OfferLetter.objects.filter(application_id=application.pk).count()
    if letter is None:
        return {"state": None, "letter_count": count}
    return {
        "state": letter.state,
        "reference_no": letter.reference_no,
        "designation": letter.designation,
        "joining_date": letter.joining_date,
        "accept_by": letter.accept_by,
        "overdue": is_overdue(letter, today),
        "released_at": letter.released_at,
        "responded_at": letter.responded_at,
        "letter_count": count,
    }
