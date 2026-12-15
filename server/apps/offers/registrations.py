"""Hooks of the offers app into the core registries (imported by ``OffersConfig.ready``).

* ``document_access`` for ``offer_template.*``: the template file and its previews are visible to
  whoever manages templates or views offers in that company; letters (U27) register their own;
* ``file_rules``: templates are .docx up to 10 MB, previews are PDF;
* ``job_readiness``: ``OFFER_TEMPLATE_MISSING`` until the job has a usable template;
* ``job_clone_hooks``: a cloned job picks the same template;
* U27: ``document_access`` for letters, letter previews and the hiring record (the record only for
  ``hiring_record.view``), their ``file_rules`` (PDF), and the candidate's ``offer`` status
  section, registered with a ``fields`` allowlist (U20 re-check).
"""

from __future__ import annotations

from apps.offers import company_init, hiring_record, letters, services
from apps.offers.selectors import job_offer_template
from core import registries


def _template_access(ctx, document, action: str) -> bool:
    if (
        ctx is None
        or getattr(ctx, "company", None) is None
        or document.company_id != ctx.company.pk
    ):
        return False
    if action not in ("view", "download", "print"):
        return False
    return ctx.has("offer_templates.manage") or ctx.has("offers.view")


def _owning_application_ids(model, document):
    """The application of the letter / preview / record that owns ``document`` (a subquery)."""
    return model.objects.filter(pk=document.owner_id, application__company_id=document.company_id)


def _letter_file_access(ctx, document, action: str, *, model_name: str, key: str) -> bool:
    from django.core.exceptions import ValidationError

    from apps.applications.scoping import visible_applications
    from apps.offers import models

    if ctx is None or getattr(ctx, "company", None) is None:
        return False
    if document.company_id != ctx.company.pk or document.owner_id is None:
        return False
    if action not in ("view", "download", "print"):
        return False
    try:
        owner = _owning_application_ids(getattr(models, model_name), document)
        application_ids = owner.values("application_id")
        if not application_ids:
            return False
        if not visible_applications(ctx, need=key).filter(pk__in=application_ids).exists():
            return False
        if action == "print":
            return (
                visible_applications(ctx, need="applications.print")
                .filter(pk__in=application_ids)
                .exists()
            )
        return True
    except (ValueError, TypeError, ValidationError):
        return False


def _letter_access(ctx, document, action: str) -> bool:
    """A released letter: whoever may view offers on that application (the candidate reads it on
    the status page, through its own audited endpoint)."""
    return _letter_file_access(ctx, document, action, model_name="OfferLetter", key="offers.view")


def _preview_access(ctx, document, action: str) -> bool:
    """A preview is for the person who releases: ``offers.release`` on that application."""
    return _letter_file_access(
        ctx, document, action, model_name="OfferPreview", key="offers.release"
    )


def _record_access(ctx, document, action: str) -> bool:
    """The hiring record holds the negotiated salary: ``hiring_record.view`` only (HR admin)."""
    return _letter_file_access(
        ctx, document, action, model_name="HiringRecord", key="hiring_record.view"
    )


def _offer_section(application):
    from apps.offers import candidate_service

    return candidate_service.section(application)


def _template_ready(job) -> list[str]:
    return [] if job_offer_template(job) is not None else ["OFFER_TEMPLATE_MISSING"]


def _clone(*, source_job, new_job, ctx) -> None:
    services.clone_job_template(source_job=source_job, new_job=new_job, ctx=ctx)


registries.document_access.register("offer_template.", _template_access)
registries.file_rules.register(
    services.TEMPLATE_OWNER,
    registries.FileRules(allowed=frozenset({"docx"}), max_bytes=services.TEMPLATE_MAX_BYTES),
)
registries.file_rules.register(
    services.PREVIEW_OWNER,
    registries.FileRules(allowed=frozenset({"pdf"}), max_bytes=services.PREVIEW_MAX_BYTES),
)
registries.job_readiness.register("offers", _template_ready)
registries.job_clone_hooks.register("offers", _clone)
registries.document_access.register(letters.LETTER_OWNER, _letter_access)
registries.document_access.register(letters.PREVIEW_OWNER, _preview_access)
registries.document_access.register(hiring_record.RECORD_OWNER, _record_access)
for _owner in (letters.LETTER_OWNER, letters.PREVIEW_OWNER, hiring_record.RECORD_OWNER):
    registries.file_rules.register(
        _owner, registries.FileRules(allowed=frozenset({"pdf"}), max_bytes=letters.PDF_MAX_BYTES)
    )
registries.status_sections.register(
    "offer",
    _offer_section,
    order=30,
    fields=(
        "state",
        "reference_no",
        "designation",
        "joining_date",
        "accept_by",
        "overdue",
        "document_path",
        "can_respond",
    ),
)

# U41: the offer letter templates of a new company (fresh DRAFT seed, or a copy of a company's).
registries.company_initialisers.register("offer_templates", company_init.initialise, order=40)
