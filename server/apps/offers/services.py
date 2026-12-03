"""Offer letter templates: upload, versions, checks, preview, the job's choice, DRAFT seeds.

Every template, uploaded or seeded, goes through the same gate (``vet_docx``):

1. ``core.pdf.check_docx_safe``: no external links, macros, OLE, include fields, bombs
   (DOCX_UNSAFE);
2. ``docx_fields`` must be a subset of the twelve merge fields (UNKNOWN_MERGE_FIELD, naming them);
3. the salary-word check on ``docx_text`` (SALARY_WORDS_FOUND, ``fieldErrors.lines``).

A refused upload leaves nothing behind (the file row is rolled back) but is logged as
``offers.template.rejected``. Versions: the same name (ignoring case) again gives ``version + 1``;
old versions are never changed or removed, so letters made from them stay readable.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field

import structlog
from django.db import IntegrityError, transaction

from apps.companies.models import Company
from apps.jobs.models import JobPost
from apps.jobs.scoping import job_permissions
from apps.offers import merge_fields, salary_words, seed_docx
from apps.offers.models import JobOfferTemplate, OfferTemplate
from apps.offers.selectors import latest_version
from core import ratelimit, storage
from core.errors import Conflict, DomainError, Forbidden, NotFound, ValidationFailed
from core.events import record_event
from core.formatting import to_ist
from core.pdf import check_docx_safe, docx_fields, docx_text, docx_to_pdf, render_docx

log = structlog.get_logger("hrms.offers")

TEMPLATE_OWNER = "offer_template.docx"
PREVIEW_OWNER = "offer_template.preview"
TEMPLATE_MAX_BYTES = 10 * 1024 * 1024
PREVIEW_MAX_BYTES = 20 * 1024 * 1024
NAME_MAX = 200
PREVIEWS_PER_MINUTE = 10


# --- the checks ---------------------------------------------------------------


@dataclass
class Analysis:
    fields: set[str] = field(default_factory=set)
    unknown_fields: list[str] = field(default_factory=list)
    salary_lines: list[str] = field(default_factory=list)
    unsafe: str = ""  # the DOCX_UNSAFE message, if any

    @property
    def passed(self) -> bool:
        return not (self.unsafe or self.unknown_fields or self.salary_lines)


def analyse(data: bytes) -> Analysis:
    """Run every check and report all findings (used by ``check``); nothing is raised for a
    finding, only for a broken call."""
    result = Analysis()
    try:
        check_docx_safe(data)
    except ValidationFailed as exc:
        result.unsafe = exc.detail
        return result
    result.fields = docx_fields(data)
    result.unknown_fields = sorted(result.fields - merge_fields.ALLOWED)
    result.salary_lines = salary_words.find_salary_lines(docx_text(data))
    return result


def _salary_error(lines: list[str]) -> ValidationFailed:
    count = len(lines)
    return ValidationFailed(
        f"The letter mentions pay on {count} line{'s' if count != 1 else ''}. An offer letter "
        "must not state salary or allowances; remove the wording and upload it again.",
        code="SALARY_WORDS_FOUND",
        field_errors={"lines": lines},
    )


def _unknown_fields_error(unknown: list[str]) -> ValidationFailed:
    return ValidationFailed(
        "The template uses merge fields that are not allowed: " + ", ".join(unknown) + ". "
        "Allowed: " + ", ".join(merge_fields.MERGE_FIELDS) + ".",
        code="UNKNOWN_MERGE_FIELD",
        field_errors={"mergeFields": unknown},
    )


def vet_docx(data: bytes) -> set[str]:
    """Raise for the first problem, else return the merge fields the document uses."""
    check_docx_safe(data)
    fields = docx_fields(data)
    unknown = sorted(fields - merge_fields.ALLOWED)
    if unknown:
        raise _unknown_fields_error(unknown)
    lines = salary_words.find_salary_lines(docx_text(data))
    if lines:
        raise _salary_error(lines)
    return fields


def check_filled_letter(docx: bytes) -> None:
    """The salary-word check on a *filled* letter (preview, and release in U27): a value such as a
    designation could carry pay wording into a clean template."""
    lines = salary_words.find_salary_lines(docx_text(docx))
    if lines:
        raise _salary_error(lines)


# --- upload and versions ------------------------------------------------------


def clean_name(raw) -> str:
    name = re.sub(r"\s+", " ", str(raw or "")).strip()
    if not name:
        raise ValidationFailed(
            "Please correct the highlighted fields.",
            field_errors={"name": ["Give the template a name."]},
        )
    if len(name) > NAME_MAX:
        raise ValidationFailed(
            "Please correct the highlighted fields.",
            field_errors={"name": [f"Use {NAME_MAX} characters or fewer."]},
        )
    return name


def _store_template(
    *, company: Company, name: str, data: bytes, filename: str, actor, request, is_draft_seed: bool
) -> OfferTemplate:
    """Vet, store and number a template. Runs in one transaction: a refusal leaves no file."""
    with transaction.atomic():
        Company.objects.select_for_update().get(pk=company.pk)  # one numbering at a time
        document = storage.put_file(
            data=data,
            filename=filename,
            allowed={"docx"},
            max_bytes=TEMPLATE_MAX_BYTES,
            owner_type=TEMPLATE_OWNER,
            company=company,
            kind="offer_template",
            actor=actor,
            request=request,
        )
        fields = vet_docx(data)
        newest = (
            OfferTemplate.objects.filter(company=company, name__iexact=name)
            .order_by("-version")
            .first()
        )
        try:
            with transaction.atomic():
                template = OfferTemplate.objects.create(
                    company=company,
                    name=newest.name if newest else name,
                    version=(newest.version + 1) if newest else 1,
                    document=document,
                    merge_fields=sorted(fields),
                    salary_check_passed=True,
                    is_draft_seed=is_draft_seed,
                    created_by=actor,
                    updated_by=actor,
                )
        except IntegrityError:
            raise Conflict(
                "Another upload of this template was saved at the same time. Retry."
            ) from None
        storage.attach(
            [document.pk], owner_type=TEMPLATE_OWNER, owner_id=template.pk, company=company
        )
        record_event(
            event_type="offers.template.uploaded",
            actor=actor,
            company=company,
            subject=template,
            request=request,
            payload={
                "name": template.name,
                "version": template.version,
                "filename": document.original_filename,
                "merge_fields": sorted(fields),
                "is_draft_seed": is_draft_seed,
            },
        )
        return template


def upload_template(*, ctx, name, upload, request=None) -> OfferTemplate:
    """Upload a .docx. A new upload under an existing name is its next version."""
    if upload is None:
        raise ValidationFailed(
            "Choose a Word (.docx) file.", field_errors={"file": ["Choose a .docx file."]}
        )
    filename = upload.name or "template.docx"
    clean = clean_name(
        name if str(name or "").strip() else re.sub(r"\.docx$", "", filename, flags=re.I)
    )
    data = upload.read(TEMPLATE_MAX_BYTES + 1)
    try:
        return _store_template(
            company=ctx.company,
            name=clean,
            data=data,
            filename=filename,
            actor=ctx.actor,
            request=request,
            is_draft_seed=False,
        )
    except DomainError as exc:
        # A refusal is part of the security trail (a macro upload, say); no file content is logged.
        record_event(
            event_type="offers.template.rejected",
            actor=ctx.actor,
            company=ctx.company,
            subject_type="offers.offertemplate",
            request=request,
            payload={"name": clean, "filename": filename, "code": exc.code},
        )
        raise


def get_template(ctx, template_id) -> OfferTemplate:
    try:
        template = OfferTemplate.objects.filter(company=ctx.company, pk=template_id).first()
    except (ValueError, TypeError):
        template = None
    if template is None:
        raise NotFound("We could not find that template.")
    return template


def check_template(*, ctx, template_id, request=None) -> tuple[OfferTemplate, Analysis]:
    """Re-run every check on the stored file and keep the result on the row."""
    template = get_template(ctx, template_id)
    result = analyse(storage.read_bytes(template.document))
    with transaction.atomic():
        locked = OfferTemplate.objects.select_for_update().get(pk=template.pk)
        changed = locked.salary_check_passed != result.passed or locked.merge_fields != sorted(
            result.fields
        )
        if changed:
            locked.salary_check_passed = result.passed
            locked.merge_fields = sorted(result.fields)
            locked.updated_by = ctx.actor
            locked.save(
                update_fields=["salary_check_passed", "merge_fields", "updated_by", "updated_at"]
            )
        record_event(
            event_type="offers.template.checked",
            company=ctx.company,
            subject=locked,
            request=request,
            payload={"passed": result.passed, "name": locked.name, "version": locked.version},
        )
    return locked, result


# --- preview ------------------------------------------------------------------


def preview_template(*, ctx, template_id, request=None):
    """Fill the template with sample values and convert it to a PDF ``Document`` for the viewer.

    Heavy (LibreOffice), so limited to ten per user per minute. The filled letter gets the
    salary-word check too.
    """
    template = get_template(ctx, template_id)
    user_key = getattr(ctx.actor, "pk", "system")
    ratelimit.check_or_raise(
        f"offer-preview:{user_key}", limit=PREVIEWS_PER_MINUTE, window_seconds=60
    )
    source = storage.read_bytes(template.document)
    today = to_ist(dt.datetime.now(dt.UTC)).date()
    filled = render_docx(
        source,
        merge_fields.sample_context(ctx.company, today=today),
        allowed_fields=set(merge_fields.ALLOWED),
    )
    check_filled_letter(filled)
    pdf = docx_to_pdf(filled)  # no transaction is held while LibreOffice runs
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "-", template.name).strip("-") or "template"
    with transaction.atomic():
        document = storage.put_file(
            data=pdf,
            filename=f"preview-{safe_name}-v{template.version}.pdf",
            allowed={"pdf"},
            max_bytes=PREVIEW_MAX_BYTES,
            owner_type=PREVIEW_OWNER,
            owner_id=template.pk,
            company=ctx.company,
            kind="offer_template_preview",
            actor=ctx.actor,
            request=request,
        )
        record_event(
            event_type="offers.template.previewed",
            company=ctx.company,
            subject=template,
            request=request,
            payload={"name": template.name, "version": template.version},
        )
    return template, document, storage.pdf_page_count(pdf)


# --- the job's choice (tab 6) -------------------------------------------------


def set_job_template(*, ctx, job: JobPost, template_id, request=None) -> JobOfferTemplate | None:
    """Choose (or, with ``template_id=None``, clear) the offer template of a job.

    Needs ``offer_templates.manage`` on the job. The template must be this company's and have
    passed its checks. The latest version of the same name is what letters use later (AS-20)."""
    if "offer_templates.manage" not in job_permissions(ctx, job):
        raise Forbidden("You do not have permission to do that on this job.")
    template = None
    if template_id not in (None, ""):
        template = (
            OfferTemplate.objects.filter(company=ctx.company, pk=template_id).first()
            if _is_uuid(template_id)
            else None
        )
        if template is None:
            raise ValidationFailed(
                "Please correct the highlighted fields.",
                field_errors={"templateId": ["Choose one of your company's templates."]},
            )
        if not template.salary_check_passed:
            raise ValidationFailed(
                "This template did not pass the salary-wording check and cannot be used.",
                code="SALARY_WORDS_FOUND",
                field_errors={"templateId": ["This template did not pass the salary check."]},
            )
    with transaction.atomic():
        locked_job = JobPost.objects.select_for_update().get(pk=job.pk)
        current = JobOfferTemplate.objects.filter(job_post=locked_job).first()
        before = str(current.template_id) if current else None
        after = str(template.pk) if template else None
        if before == after:
            return current
        if template is None:
            assert current is not None
            current.delete()
            result = None
        elif current is None:
            result = JobOfferTemplate.objects.create(
                job_post=locked_job, template=template, created_by=ctx.actor, updated_by=ctx.actor
            )
        else:
            current.template = template
            current.updated_by = ctx.actor
            current.save()
            result = current
        record_event(
            event_type="offers.job_template.set",
            company=ctx.company,
            subject=locked_job,
            request=request,
            payload={
                "before": {"offer_template": before},
                "after": {"offer_template": after},
                "name": template.name if template else "",
            },
        )
        return result


def _is_uuid(value) -> bool:
    import uuid

    try:
        uuid.UUID(str(value))
    except ValueError:
        return False
    return True


def clone_job_template(*, source_job: JobPost, new_job: JobPost, ctx) -> None:
    """Job clone hook: the new job picks the same template unless it already has a choice."""
    choice = JobOfferTemplate.objects.filter(job_post=source_job).select_related("template").first()
    if choice is None or JobOfferTemplate.objects.filter(job_post=new_job).exists():
        return
    template = latest_version(choice.template) or choice.template
    with transaction.atomic():
        JobOfferTemplate.objects.create(
            job_post=new_job, template=template, created_by=ctx.actor, updated_by=ctx.actor
        )
        record_event(
            event_type="offers.job_template.set",
            company=new_job.company,
            subject=new_job,
            payload={
                "before": {"offer_template": None},
                "after": {"offer_template": str(template.pk)},
                "name": template.name,
                "cloned_from": str(source_job.pk),
            },
        )


# --- DRAFT seeds (I03) --------------------------------------------------------


def seed_draft_template(company: Company) -> tuple[OfferTemplate, bool]:
    """The company's DRAFT placeholder template; ``(template, created)``. Idempotent: a company
    that already has a draft seed (any version) gets nothing new, and HR's edits are never
    touched."""
    existing = (
        OfferTemplate.objects.filter(company=company, is_draft_seed=True)
        .order_by("-version")
        .first()
    )
    if existing is not None:
        return existing, False
    template = _store_template(
        company=company,
        name=seed_docx.DRAFT_NAME,
        data=seed_docx.build_draft_docx(),
        filename="offer-letter-DRAFT.docx",
        actor=None,
        request=None,
        is_draft_seed=True,
    )
    return template, True
