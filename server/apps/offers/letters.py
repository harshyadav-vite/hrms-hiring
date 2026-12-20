"""Offer letters (U27 C1, C2): preview, release, revise, withdraw.

The flow (plan "Releasing the offer"):

1. ``preview_letter`` fills the job's template with the inputs, checks the *filled* text for pay
   wording (I04), converts it to PDF and stores an ``OfferPreview`` (``inputs_hash``). It uses no
   reference number (AS-20): the letter says "(assigned on release)".
2. ``release_letter`` locks the application, re-checks the gate and that nothing the preview was
   made from has changed, takes the D08 reference number, fills the very same template version
   again with the reference, checks the final .docx and the PDF text for pay wording, saves
   ``OfferLetter(state=released)``, moves the application to Offer and emails the candidate.
   The released letter equals the preview in every field except the reference number (AS-20).
3. ``revise_letter`` is a new letter that supersedes a released one (a released letter is never
   edited); ``withdraw_letter`` takes back an unanswered offer and returns the application to
   Documents, still verified (I07).

LibreOffice runs inside the release transaction on purpose: the reference number, the saved letter
and the stage move are then one unit (a failed conversion leaves no gap in the numbering and no
half-released offer). ``core.pdf.docx_to_pdf`` holds the system-wide advisory lock and a private
profile for the whole run (CONTRACTS 4.24). Pay wording is refused with ``SALARY_WORDS_FOUND`` and
the matching lines.

Nothing here knows the negotiated salary: it is never a merge field, never in the letter, the
email or any payload of this module.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import uuid
from dataclasses import dataclass
from typing import Any

import structlog
from django.db import transaction
from django.utils import timezone

from apps.applications.kernel import lock_application, move_stage
from apps.applications.models import Application
from apps.applications.scoping import get_application_for
from apps.companies.models import SenderAddress
from apps.documents import selectors as document_selectors
from apps.masters import selectors as masters
from apps.masters.models import Signatory
from apps.offers import merge_fields, salary_words, services
from apps.offers.models import OfferLetter, OfferPreview, OfferTemplate
from apps.offers.selectors import job_offer_template
from core import ratelimit, storage
from core.errors import Conflict, NotFound, StateNotAllowed, ValidationFailed
from core.events import record_event
from core.formatting import fmt_date_long
from core.messaging import Attachment, send_email
from core.pdf import docx_to_pdf, pdf_text, render_docx
from core.sequences import ist_today, offer_reference

log = structlog.get_logger("hrms.offers")

LETTER_OWNER = "offers.letter"
PREVIEW_OWNER = "offers.preview"
PDF_MAX_BYTES = 20 * 1024 * 1024
PREVIEWS_PER_MINUTE = 10
REVISES_PER_MINUTE = 5
DEFAULT_ACCEPT_DAYS = 7
REASON_MAX = 500
DESIGNATION_MAX = 200
SIGNATORY_MAX = 120
REFERENCE_PLACEHOLDER = "(assigned on release)"
DEFAULT_SIGNATORY_TITLE = "Authorised Signatory"

DOCUMENTS_NOT_VERIFIED = "DOCUMENTS_NOT_VERIFIED"
PREVIEW_STALE = "PREVIEW_STALE"
TEMPLATE_IS_DRAFT = "TEMPLATE_IS_DRAFT"
OPENINGS_EXCEEDED = "OPENINGS_EXCEEDED"
DRAFT_TEMPLATE = "DRAFT_TEMPLATE"


# --- inputs -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class LetterInputs:
    designation: str
    joining_date: dt.date
    accept_by: dt.date
    sender_id: str | None
    signatory_name: str
    signatory_title: str
    # The master row the name and title were copied from (None for typed or default values). The
    # name and title above are the snapshot: a later master edit never changes a letter.
    signatory_id: str | None = None

    def as_json(self) -> dict[str, Any]:
        return {
            "designation": self.designation,
            "joining_date": self.joining_date.isoformat(),
            "accept_by": self.accept_by.isoformat(),
            "sender_id": self.sender_id,
            "signatory_name": self.signatory_name,
            "signatory_title": self.signatory_title,
            "signatory_id": self.signatory_id,
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> LetterInputs:
        return cls(
            designation=data["designation"],
            joining_date=dt.date.fromisoformat(data["joining_date"]),
            accept_by=dt.date.fromisoformat(data["accept_by"]),
            sender_id=data.get("sender_id"),
            signatory_name=data["signatory_name"],
            signatory_title=data["signatory_title"],
            signatory_id=data.get("signatory_id"),
        )


def _one_line(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def clean_reason(raw: Any) -> str:
    reason = _one_line(raw)
    if not reason:
        raise ValidationFailed(
            "A reason is required.", field_errors={"reason": ["Enter the reason."]}
        )
    if len(reason) > REASON_MAX:
        raise ValidationFailed(
            "Please correct the highlighted fields.",
            field_errors={"reason": [f"Use {REASON_MAX} characters or fewer."]},
        )
    return reason


def clean_sender(ctx, sender_id) -> SenderAddress | None:
    if not sender_id:
        return None
    sender = SenderAddress.objects.filter(
        pk=sender_id, company_id=ctx.company.pk, status="active"
    ).first()
    if sender is None:
        raise ValidationFailed(
            "Choose one of the company's sender addresses.",
            field_errors={"senderId": ["Choose a sender from the list."]},
        )
    return sender


def clean_signatory(ctx, signatory_id) -> Signatory | None:
    """The chosen signatory must be an active row of this company (SEC-V16-02: another company's
    id and an unknown id give the same 400)."""
    if signatory_id in (None, ""):
        return None
    try:
        key = uuid.UUID(str(signatory_id))
    except (ValueError, TypeError):
        key = None
    row = (
        Signatory.objects.filter(pk=key, company_id=ctx.company.pk, status="active").first()
        if key
        else None
    )
    if row is None:
        raise ValidationFailed(
            "Choose one of the company's signatories.",
            field_errors={"signatoryId": ["Choose a signatory from the list."]},
        )
    return row


def _recheck_signatory(ctx, inputs: LetterInputs) -> None:
    """A signatory switched off between preview and release is refused with the preview's own
    400 on ``signatoryId``, so the user picks again and previews again."""
    if inputs.signatory_id:
        clean_signatory(ctx, inputs.signatory_id)


def clean_inputs(ctx, raw: dict[str, Any]) -> tuple[LetterInputs, SenderAddress | None]:
    """Validate what the dialog sent. Dates must make sense in IST today."""
    today = ist_today()
    errors: dict[str, list[str]] = {}
    designation = _one_line(raw.get("designation"))
    if not designation:
        errors["designation"] = ["Enter the designation."]
    elif len(designation) > DESIGNATION_MAX:
        errors["designation"] = [f"Use {DESIGNATION_MAX} characters or fewer."]
    joining = raw.get("joining_date")
    accept_by = raw.get("accept_by") or (today + dt.timedelta(days=DEFAULT_ACCEPT_DAYS))
    if joining is None:
        errors["joiningDate"] = ["Enter the joining date."]
    elif joining < today:
        errors["joiningDate"] = ["The joining date cannot be in the past."]
    if accept_by < today:
        errors["acceptBy"] = ["The accept-by date cannot be in the past."]
    elif joining is not None and joining < accept_by and "joiningDate" not in errors:
        errors["joiningDate"] = ["The joining date cannot be before the accept-by date."]
    sender = clean_sender(ctx, raw.get("sender_id"))
    chosen = None
    try:
        chosen = clean_signatory(ctx, raw.get("signatory_id"))
    except ValidationFailed as exc:
        errors.update(exc.field_errors or {})
    if chosen is not None:
        # a master row wins over typed text: name and title are copied now (snapshot)
        signatory_name, signatory_title = chosen.name, chosen.title
    else:
        # the fallback name (sender or company) is cut to fit; typed text is refused when too long
        signatory_name = (
            _one_line(raw.get("signatory_name"))
            or (sender.from_name if sender else ctx.company.name)[:SIGNATORY_MAX].strip()
        )
        signatory_title = _one_line(raw.get("signatory_title")) or DEFAULT_SIGNATORY_TITLE
        for key, value in (("signatoryName", signatory_name), ("signatoryTitle", signatory_title)):
            if len(value) > SIGNATORY_MAX:
                errors[key] = [f"Use {SIGNATORY_MAX} characters or fewer."]
    if errors:
        raise ValidationFailed("Please correct the highlighted fields.", field_errors=errors)
    return (
        LetterInputs(
            designation=designation,
            joining_date=joining,
            accept_by=accept_by,
            sender_id=str(sender.pk) if sender else None,
            signatory_name=signatory_name,
            signatory_title=signatory_title,
            signatory_id=str(chosen.pk) if chosen else None,
        ),
        sender,
    )


def build_context(
    application: Application,
    inputs: LetterInputs,
    *,
    offer_date: dt.date,
    reference_no: str,
) -> dict[str, str]:
    """The twelve merge fields, nothing else. Dates read "30 Nov 2026" in letters (D01)."""
    job = application.job_post
    company = application.company
    locations = ", ".join(sorted(job.locations.values_list("name", flat=True)))
    return {
        "candidate_name": application.candidate.full_name,
        "designation": inputs.designation,
        "department": job.department.name,
        "location": locations,
        "company_name": company.name,
        "company_address": (company.address or "").replace("\n", ", "),
        "joining_date": fmt_date_long(inputs.joining_date),
        "accept_by": fmt_date_long(inputs.accept_by),
        "offer_date": fmt_date_long(offer_date),
        "reference_no": reference_no,
        "signatory_name": inputs.signatory_name,
        "signatory_title": inputs.signatory_title,
    }


def inputs_hash(
    application: Application, template: OfferTemplate, context: dict[str, str], sender_id
) -> str:
    """What a preview was made from: the application, the template version and every value that
    reaches the letter (the reference number is not one of them: it is assigned at release)."""
    body = {k: v for k, v in context.items() if k != "reference_no"}
    raw = json.dumps(
        {
            "application": str(application.pk),
            "template": str(template.pk),
            "context": body,
            "sender": str(sender_id) if sender_id else None,
        },
        sort_keys=True,
        ensure_ascii=True,
    )
    return hashlib.sha256(raw.encode()).hexdigest()


# --- gates --------------------------------------------------------------------------------------


def documents_verified(application_id) -> bool:
    """The newest document request that was not cancelled is verified."""
    current = document_selectors.current_request(application_id)
    return current is not None and current.state == "verified"


def released_letter(application_id) -> OfferLetter | None:
    return OfferLetter.objects.filter(application_id=application_id, state="released").first()


def _release_gate(application: Application) -> None:
    """The first release (or a re-release after a withdrawal): stage Documents and the request
    verified. Run under the row lock at release."""
    if not application.is_open or application.stage in ("offer", "hired", "offer_declined"):
        raise StateNotAllowed(
            "An offer cannot be released for this application in its current state."
        )
    if application.stage != "documents":
        raise Conflict(
            "The candidate has not reached the Documents stage, so no offer can be released.",
            code=DOCUMENTS_NOT_VERIFIED,
        )
    if released_letter(application.pk) is not None:
        raise StateNotAllowed("An offer letter is already released for this candidate.")
    if not documents_verified(application.pk):
        raise Conflict(
            "Every required document must be verified before the offer letter is released.",
            code=DOCUMENTS_NOT_VERIFIED,
        )


def _revise_gate(application: Application, letter: OfferLetter) -> None:
    if letter.state != "released" or application.stage != "offer" or not application.is_open:
        raise StateNotAllowed("Only a released letter that has not been answered can be revised.")


def mode_for(application: Application) -> str:
    """``release`` or ``revise``: what a preview is for, decided by where the application is."""
    if application.is_open and application.stage == "offer":
        if released_letter(application.pk) is None:
            raise StateNotAllowed("There is no released offer letter to revise.")
        return "revise"
    _release_gate(application)
    return "release"


def effective_template(application: Application) -> OfferTemplate:
    template = job_offer_template(application.job_post)
    if template is None:
        raise Conflict(
            "This job has no offer letter template that passed its checks. Choose one in the "
            "job's Offer tab.",
            code="OFFER_TEMPLATE_MISSING",
        )
    return template


def openings_warnings(application: Application, *, mode: str) -> list[str]:
    """I08: more released + accepted letters than openings warns; it never blocks."""
    job = application.job_post
    live = (
        OfferLetter.objects.filter(application__job_post=job, state__in=("released", "accepted"))
        .values("application_id")
        .distinct()
        .count()
    )
    mine = 0 if mode == "revise" else 1
    return [OPENINGS_EXCEEDED] if live + mine > job.openings else []


# --- the rendering shared by preview and release ------------------------------------------------


def _fill_and_check(template: OfferTemplate, context: dict[str, str]) -> bytes:
    """Fill the template and run the salary-word check on the *filled* text (AS-214: document
    properties included)."""
    source = storage.read_bytes(template.document)
    filled = render_docx(source, context, allowed_fields=set(merge_fields.ALLOWED))
    services.check_filled_letter(filled)
    return filled


def _check_pdf_text(pdf: bytes) -> None:
    lines: list[str] = []
    for page in pdf_text(pdf):
        lines.extend(salary_words.find_salary_lines([line for line in page.splitlines() if line]))
    if lines:
        raise services._salary_error(lines)


def _safe_filename(reference: str) -> str:
    return "offer-letter-" + (re.sub(r"[^A-Za-z0-9._-]+", "-", reference).strip("-") or "letter")


# --- preview ------------------------------------------------------------------------------------


def preview_letter(*, ctx, application_id, raw: dict[str, Any], request=None):
    """Fill, check and convert; store the preview. Returns ``(preview, warnings)``. Heavy
    (LibreOffice), so ten a minute per user."""
    application = get_application_for(ctx, application_id, need="offers.release")
    ratelimit.check_or_raise(
        f"offer-letter-preview:{getattr(ctx.actor, 'pk', 'system')}",
        limit=PREVIEWS_PER_MINUTE,
        window_seconds=60,
    )
    mode = mode_for(application)
    template = effective_template(application)
    inputs, _sender = clean_inputs(ctx, raw)
    today = ist_today()
    context = build_context(
        application, inputs, offer_date=today, reference_no=REFERENCE_PLACEHOLDER
    )
    filled = _fill_and_check(template, context)
    pdf = docx_to_pdf(filled)  # no transaction is held while LibreOffice runs
    _check_pdf_text(pdf)
    warnings = openings_warnings(application, mode=mode)
    if template.is_draft_seed:
        warnings.append(DRAFT_TEMPLATE)
    digest = inputs_hash(application, template, context, inputs.sender_id)
    with transaction.atomic():
        document = storage.put_file(
            data=pdf,
            filename=f"{_safe_filename('preview')}.pdf",
            allowed={"pdf"},
            max_bytes=PDF_MAX_BYTES,
            owner_type=PREVIEW_OWNER,
            company=ctx.company,
            kind="offer_letter_preview",
            actor=ctx.actor,
            request=request,
        )
        preview = OfferPreview.objects.create(
            application=application,
            template=template,
            inputs={"letter": inputs.as_json(), "offer_date": today.isoformat(), "mode": mode},
            inputs_hash=digest,
            pdf=document,
            created_by=ctx.actor,
            updated_by=ctx.actor,
        )
        storage.attach(
            [document.pk], owner_type=PREVIEW_OWNER, owner_id=preview.pk, company=ctx.company
        )
        record_event(
            event_type="offers.letter.previewed",
            company=ctx.company,
            subject=preview,
            request=request,
            payload={
                "application_id": str(application.pk),
                "template_id": str(template.pk),
                "template_version": template.version,
                "mode": mode,
                "warnings": warnings,
            },
        )
    return preview, warnings


def get_preview(application: Application, preview_id) -> OfferPreview:
    try:
        uuid.UUID(str(preview_id))
    except (ValueError, TypeError):
        raise NotFound("We could not find that preview.") from None
    preview = OfferPreview.objects.filter(pk=preview_id, application=application).first()
    if preview is None:
        raise NotFound("We could not find that preview.")
    return preview


def _stale(detail: str = "") -> Conflict:
    return Conflict(
        detail
        or "The letter inputs, the template or the candidate's details changed after the "
        "preview. Preview the letter again.",
        code=PREVIEW_STALE,
    )


def _consume_preview(preview: OfferPreview) -> None:
    """A preview makes one letter: a second release or revise from it is stale (each takes a
    reference number, runs LibreOffice and emails the candidate). Run under the application lock."""
    row = OfferPreview.objects.select_for_update().get(pk=preview.pk)
    if row.used_at is not None:
        raise _stale("This preview was already used. Preview the letter again.")
    row.used_at = timezone.now()
    row.save(update_fields=["used_at", "updated_at"])


def _inputs_from_preview(preview: OfferPreview) -> tuple[LetterInputs, dt.date]:
    stored = preview.inputs or {}
    return LetterInputs.from_json(stored["letter"]), dt.date.fromisoformat(stored["offer_date"])


def _verify_preview(
    application: Application, preview: OfferPreview
) -> tuple[OfferTemplate, LetterInputs, dt.date]:
    """The preview must still describe the letter that would be made now (AS-20)."""
    template = effective_template(application)
    if template.pk != preview.template_id:
        raise _stale()
    inputs, offer_date = _inputs_from_preview(preview)
    if offer_date != ist_today():
        raise _stale("The preview is from an earlier day. Preview the letter again.")
    context = build_context(
        application, inputs, offer_date=offer_date, reference_no=REFERENCE_PLACEHOLDER
    )
    if inputs_hash(application, template, context, inputs.sender_id) != preview.inputs_hash:
        raise _stale()
    return template, inputs, offer_date


def _render_final(
    application: Application,
    template: OfferTemplate,
    inputs: LetterInputs,
    offer_date: dt.date,
    reference: str,
) -> bytes:
    context = build_context(application, inputs, offer_date=offer_date, reference_no=reference)
    filled = _fill_and_check(template, context)
    pdf = docx_to_pdf(filled)
    _check_pdf_text(pdf)
    return pdf


def _store_letter(
    *,
    ctx,
    application: Application,
    template: OfferTemplate,
    inputs: LetterInputs,
    reference: str,
    pdf: bytes,
    supersedes: OfferLetter | None,
    revise_reason: str,
    request,
) -> OfferLetter:
    document = storage.put_file(
        data=pdf,
        filename=f"{_safe_filename(reference)}.pdf",
        allowed={"pdf"},
        max_bytes=PDF_MAX_BYTES,
        owner_type=LETTER_OWNER,
        company=ctx.company,
        kind="offer_letter",
        actor=ctx.actor,
        request=request,
    )
    letter = OfferLetter.objects.create(
        application=application,
        template=template,
        reference_no=reference,
        designation=inputs.designation,
        joining_date=inputs.joining_date,
        accept_by=inputs.accept_by,
        pdf=document,
        released_by=ctx.actor,
        released_at=timezone.now(),
        state="released",
        supersedes=supersedes,
        revise_reason=revise_reason,
        created_by=ctx.actor,
        updated_by=ctx.actor,
    )
    storage.attach([document.pk], owner_type=LETTER_OWNER, owner_id=letter.pk, company=ctx.company)
    return letter


def _email_letter(
    *, ctx, application: Application, letter: OfferLetter, inputs: LetterInputs, request
) -> None:
    from apps.candidates.status_links import status_link_for

    candidate = application.candidate
    sender = clean_sender(ctx, inputs.sender_id) if inputs.sender_id else None
    send_email(
        company_id=ctx.company.pk,
        email_type="offer_letter",
        to=[candidate.email],
        sender_id=sender.pk if sender else None,
        context={
            "candidate_name": candidate.full_name,
            "job_title": letter.designation,
            "application_number": application.number,
            "status_link": status_link_for(application),
            "reference_no": letter.reference_no,
            "accept_by_long": fmt_date_long(letter.accept_by),
            "joining_date_long": fmt_date_long(letter.joining_date),
            "sender_name": sender.from_name if sender else "",
        },
        attachments=[
            Attachment(
                document_id=letter.pdf_id, filename=f"{_safe_filename(letter.reference_no)}.pdf"
            )
        ],
        application_id=application.pk,
        candidate_id=candidate.pk,
        triggered_by=ctx.actor,
        request=request,
        dedupe_key=f"offer-letter:{letter.pk}",
    )


# --- release ------------------------------------------------------------------------------------


def release_letter(*, ctx, application_id, preview_id, request=None):
    """Release the previewed letter. Returns ``(letter, warnings)``."""
    found = get_application_for(ctx, application_id, need="offers.release")
    preview = get_preview(found, preview_id)
    with transaction.atomic():
        application = lock_application(found.pk)
        _release_gate(application)
        template, inputs, offer_date = _verify_preview(application, preview)
        _recheck_signatory(ctx, inputs)
        _consume_preview(preview)
        if template.is_draft_seed:
            raise Conflict(
                "This job still uses the DRAFT placeholder offer letter. Upload the company's "
                "own template and choose it in the job's Offer tab before releasing.",
                code=TEMPLATE_IS_DRAFT,
            )
        reference = offer_reference(company_code=ctx.company.code, on=ist_today())
        pdf = _render_final(application, template, inputs, offer_date, reference)
        warnings = openings_warnings(application, mode="release")
        letter = _store_letter(
            ctx=ctx,
            application=application,
            template=template,
            inputs=inputs,
            reference=reference,
            pdf=pdf,
            supersedes=None,
            revise_reason="",
            request=request,
        )
        move_stage(
            application=application,
            to_stage="offer",
            source="offers.release",
            ctx=ctx,
            request=request,
        )
        _email_letter(
            ctx=ctx, application=application, letter=letter, inputs=inputs, request=request
        )
        record_event(
            event_type="offers.letter.released",
            company=ctx.company,
            subject=letter,
            request=request,
            payload={
                "before": {"stage": "documents", "offer": None},
                "after": {"stage": "offer", "offer": "released"},
                "reference_no": letter.reference_no,
                "application_id": str(application.pk),
                "template_id": str(template.pk),
                "template_version": template.version,
                "designation": letter.designation,
                "joining_date": letter.joining_date.isoformat(),
                "accept_by": letter.accept_by.isoformat(),
                "preview_id": str(preview.pk),
                "signatory_id": inputs.signatory_id,
                "signatory_name": inputs.signatory_name,
                "signatory_title": inputs.signatory_title,
                "warnings": warnings,
            },
        )
    return letter, warnings


# --- revise and withdraw ------------------------------------------------------------------------


def _get_letter(ctx, letter_id) -> OfferLetter:
    try:
        uuid.UUID(str(letter_id))
    except (ValueError, TypeError):
        raise NotFound("We could not find that offer letter.") from None
    letter = (
        OfferLetter.objects.filter(pk=letter_id, application__company=ctx.company)
        .select_related("application")
        .first()
    )
    if letter is None:
        raise NotFound("We could not find that offer letter.")
    return letter


def revise_letter(
    *, ctx, letter_id, reason, preview_id, overrides: dict[str, Any] | None = None, request=None
):
    """A new letter that supersedes the released one, with a reason; emailed again. Returns
    ``(new_letter, warnings)``. ``overrides`` (designation, joiningDate, acceptBy) only confirm what
    the preview holds: a different value means the dialog is out of date."""
    old = _get_letter(ctx, letter_id)
    found = get_application_for(ctx, old.application_id, need="offers.release")
    ratelimit.check_or_raise(
        f"offer-letter-revise:{getattr(ctx.actor, 'pk', 'system')}",
        limit=REVISES_PER_MINUTE,
        window_seconds=60,
    )
    reason = clean_reason(reason)
    preview = get_preview(found, preview_id)
    with transaction.atomic():
        application = lock_application(found.pk)
        locked_old = OfferLetter.objects.select_for_update().get(pk=old.pk)
        _revise_gate(application, locked_old)
        template, inputs, offer_date = _verify_preview(application, preview)
        _recheck_signatory(ctx, inputs)
        _consume_preview(preview)
        if template.is_draft_seed:
            raise Conflict(
                "This job still uses the DRAFT placeholder offer letter.", code=TEMPLATE_IS_DRAFT
            )
        for key, value in (
            ("designation", inputs.designation),
            ("joining_date", inputs.joining_date),
            ("accept_by", inputs.accept_by),
        ):
            given = (overrides or {}).get(key)
            if given not in (None, "") and given != value:
                raise _stale("The values sent do not match the preview. Preview the letter again.")
        reference = offer_reference(company_code=ctx.company.code, on=ist_today())
        pdf = _render_final(application, template, inputs, offer_date, reference)
        locked_old.state = "superseded"
        locked_old.updated_by = ctx.actor
        locked_old.save(update_fields=["state", "updated_by", "updated_at"])
        letter = _store_letter(
            ctx=ctx,
            application=application,
            template=template,
            inputs=inputs,
            reference=reference,
            pdf=pdf,
            supersedes=locked_old,
            revise_reason=reason,
            request=request,
        )
        _email_letter(
            ctx=ctx, application=application, letter=letter, inputs=inputs, request=request
        )
        record_event(
            event_type="offers.letter.revised",
            company=ctx.company,
            subject=letter,
            request=request,
            payload={
                "before": {
                    "letter_id": str(locked_old.pk),
                    "reference_no": locked_old.reference_no,
                    "designation": locked_old.designation,
                    "joining_date": locked_old.joining_date.isoformat(),
                    "accept_by": locked_old.accept_by.isoformat(),
                    "state": "released",
                },
                "after": {
                    "letter_id": str(letter.pk),
                    "reference_no": letter.reference_no,
                    "designation": letter.designation,
                    "joining_date": letter.joining_date.isoformat(),
                    "accept_by": letter.accept_by.isoformat(),
                    "state": "released",
                    "signatory_id": inputs.signatory_id,
                    "signatory_name": inputs.signatory_name,
                    "signatory_title": inputs.signatory_title,
                },
                "reason": reason,
                "reason_source": masters.reason_source(ctx.company, "offer_revise", reason),
                "application_id": str(application.pk),
            },
        )
        warnings = openings_warnings(application, mode="revise")
    return letter, warnings


def withdraw_letter(*, ctx, letter_id, reason, request=None) -> OfferLetter:
    """Take back an unanswered offer (I07): the letter is withdrawn and the application goes back to
    Documents with the request still verified. The manager can then re-release or reject."""
    old = _get_letter(ctx, letter_id)
    found = get_application_for(ctx, old.application_id, need="offers.release")
    reason = clean_reason(reason)
    with transaction.atomic():
        application = lock_application(found.pk)
        letter = OfferLetter.objects.select_for_update().get(pk=old.pk)
        if letter.state != "released" or application.stage != "offer":
            raise StateNotAllowed(
                "Only an offer letter that has not been answered can be withdrawn."
            )
        letter.state = "withdrawn"
        letter.withdraw_reason = reason
        letter.withdrawn_at = timezone.now()
        letter.updated_by = ctx.actor
        letter.save(
            update_fields=["state", "withdraw_reason", "withdrawn_at", "updated_by", "updated_at"]
        )
        move_stage(
            application=application,
            to_stage="documents",
            source="offers.withdraw",
            ctx=ctx,
            reason=reason,
            reason_source=masters.reason_source(ctx.company, "offer_withdraw", reason),
            request=request,
        )
        record_event(
            event_type="offers.letter.withdrawn",
            company=ctx.company,
            subject=letter,
            request=request,
            payload={
                "before": {"stage": "offer", "offer": "released"},
                "after": {"stage": "documents", "offer": "withdrawn"},
                "reason": reason,
                "reason_source": masters.reason_source(ctx.company, "offer_withdraw", reason),
                "reference_no": letter.reference_no,
                "application_id": str(application.pk),
            },
        )
    return letter
