"""Submitting an application from the public apply page (G01, G07, K03, AS-05, AS-14, F11, F12).

``submit_application`` runs the whole submit in one transaction with the job row locked. Order of
the checks (each refusal stops everything after it and writes nothing):

1. the job takes applications (published, active, before its closing time, a published form);
2. the honeypot field is empty (a filled one is a generic ``VALIDATION_ERROR`` + event);
3. the form token is genuine, for this job and at least 8 seconds old (``SUBMITTED_TOO_FAST``);
4. the email answer is the OTP-verified email (the answer is overwritten with it);
5. the blacklist: email now, and the engine-cleaned phone after validation (``APPLICATION_REFUSED``,
   neutral, masked event);
6. re-apply rules G01;
7. uploaded files belong to this session (``services.uploads``), then the answers are validated by
   the shared form engine, and knockout flags are computed only after validation passes (F11);
8. candidate upsert, ``create_application``, the single-use form token spent LAST (so a failed
   submit gives the token back), the status link email.

Refusals that must leave an audit trail are collected as ``_Refused`` inside the transaction and
recorded after it ends, because an event written inside a rolled-back transaction would be lost.
"""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from django.db import transaction
from django.utils import timezone

from apps.applications.models import Application
from apps.blacklist.selectors import is_blocked
from apps.candidates import access, selectors
from apps.candidates.models import Candidate
from apps.candidates.services import uploads
from apps.candidates.status_links import status_link_for
from apps.forms.engine import clean_answers, error_messages, knockout_flags, validate_answers
from apps.forms.selectors import published_version
from apps.jobs.models import JobPost
from core.errors import Conflict, DomainError, NotFound, ValidationFailed
from core.events import record_event
from core.masking import mask_email, mask_phone
from core.messaging import send_email
from core.normalize import email_hash as hash_email
from core.normalize import phone_hash as hash_phone
from core.ratelimit import hit
from core.tenancy import system_context

log = structlog.get_logger("hrms.candidates.apply")

MIN_SECONDS_TO_SUBMIT = 8  # G07
NAME_MAX = 200
DEFAULT_CONFIRMATION = (
    "Thank you for applying. We have received your application and emailed you a link "
    "where you can follow its progress."
)
HONEYPOT_MESSAGE = "We could not submit your application. Please check the form and try again."
CLOSED_FOR_REAPPLY = ("rejected", "offer_declined", "hired")  # G01 (hired: AS logged by U20)


@dataclass(frozen=True)
class SubmitResult:
    """No status link here: the 24-hour idempotency store keeps response bodies, and a link is a
    secret. The link goes by email (``status_link_for``)."""

    number: str
    confirmation_message: str


class _Refused(Exception):
    """A refusal to raise after the transaction has ended, with the event to write first."""

    def __init__(
        self, error: DomainError, event_type: str | None = None, payload=None, company=None
    ) -> None:
        super().__init__(error.detail)
        self.error, self.event_type = error, event_type
        self.payload, self.company = payload, company


@dataclass(frozen=True)
class _AlreadyApplied:
    application_id: object


def _system_question(schema: dict, system: str) -> dict | None:
    for section in schema.get("sections", []):
        for question in section.get("items", []):
            if question.get("system") == system:
                return question
    return None


def _lock_job(job_id) -> JobPost:
    job = (
        JobPost.objects.select_for_update(of=("self",))
        .select_related("company", "department")
        .filter(pk=job_id, status="active", company__status="active")
        .first()
    )
    if job is None:
        raise NotFound("We could not find that job.")
    return job


def submit_application(
    *,
    job_id,
    email_hash: str,
    form_token: str,
    answers: dict,
    website: str,
    whatsapp_opt_in: bool,
    ip: str | None,
    request=None,
) -> SubmitResult:
    """Create the application, or raise the refusal. ``email_hash`` is the keyed hash from the
    verified apply token; the caller has already checked that the token is for ``job_id``."""
    try:
        with transaction.atomic():
            outcome = _submit(
                job_id=job_id,
                email_hash=email_hash,
                form_token=form_token,
                answers=answers,
                website=website,
                whatsapp_opt_in=whatsapp_opt_in,
                ip=ip,
                request=request,
            )
    except _Refused as refused:
        if refused.event_type:
            record_event(
                event_type=refused.event_type,
                company=refused.company,
                payload=refused.payload or {},
                request=request,
                source="public",
            )
        raise refused.error from None
    if isinstance(outcome, _AlreadyApplied):
        _resend_status_link(outcome.application_id, request=request)
        raise Conflict(
            "You have already applied for this job. We have emailed you the link to follow it.",
            code="ALREADY_APPLIED",
        )
    return outcome


def _submit(
    *, job_id, email_hash, form_token, answers, website, whatsapp_opt_in, ip, request
) -> SubmitResult | _AlreadyApplied:
    job = _lock_job(job_id)
    version = published_version(job) if selectors.job_accepting(job) else None
    if version is None:
        raise access.JobNotAccepting()
    schema = version.schema
    company = job.company
    answers = dict(answers) if isinstance(answers, dict) else {}

    # 2. honeypot
    if (website or "").strip():
        raise _Refused(
            ValidationFailed(HONEYPOT_MESSAGE),
            "candidates.apply.honeypot",
            {"job_post_id": str(job.pk)},
            company,
        )

    # 3. form token age (G07); it is spent at the very end
    token = access.read_form_token(form_token)
    if token is None or token.job_id != job.pk:
        raise access.FormTokenInvalid()
    age = (timezone.now() - token.issued_at).total_seconds()
    if age < MIN_SECONDS_TO_SUBMIT:
        raise _Refused(
            access.SubmittedTooFast(),
            "candidates.apply.too_fast",
            {"job_post_id": str(job.pk), "seconds": int(age)},
            company,
        )

    # 4. the verified email: the email answer must be that very address; it is overwritten with it
    email_q = _system_question(schema, "email")
    name_q = _system_question(schema, "full_name")
    phone_q = _system_question(schema, "phone")
    if email_q is None or name_q is None or phone_q is None:
        raise access.JobNotAccepting()  # a form without its system fields cannot take applications
    typed = answers.get(email_q["id"])
    verified_email = typed.strip() if isinstance(typed, str) else ""
    if not verified_email:
        raise ValidationFailed(
            "Some answers need attention.",
            field_errors={email_q["id"]: ["Enter your email address."]},
        )
    try:
        same = hash_email(verified_email) == email_hash
    except ValidationFailed:
        same = False
    if not same:
        raise ValidationFailed(
            "Some answers need attention.",
            field_errors={email_q["id"]: ["Use the email address you verified."]},
        )
    answers[email_q["id"]] = verified_email

    # 5. blacklist, email first (the phone is checked on the cleaned value after validation, step 7)
    if is_blocked(email=verified_email, phone=None):
        raise _blocked(job, company, verified_email, None)

    # 6. G01 re-apply rules (before the files and answers: a repeat gets this answer first)
    candidate = Candidate.objects.select_for_update().filter(email_hash=email_hash).first()
    if candidate is not None:
        earlier = Application.objects.filter(job_post=job, candidate=candidate)
        if job.one_application_per_email:
            open_application = earlier.filter(is_open=True).values_list("pk", flat=True).first()
            if open_application is not None:
                return _AlreadyApplied(open_application)
        if earlier.filter(stage__in=CLOSED_FOR_REAPPLY).exists():
            raise _Refused(
                Conflict("You cannot apply again for this job.", code="REAPPLY_NOT_ALLOWED"),
                "candidates.apply.reapply_refused",
                {"job_post_id": str(job.pk)},
                company,
            )

    # 7. files (ownership, stored metadata), then validation, then knockout flags
    answers, documents = uploads.resolve_file_answers(
        schema=schema, answers=answers, email_hash=email_hash, job=job
    )
    errors = validate_answers(schema, answers)
    if errors:
        raise ValidationFailed("Some answers need attention.", field_errors=error_messages(errors))
    cleaned = clean_answers(schema, answers)
    # the phone number the engine accepted (E.164, D05): the blacklist is checked on exactly it
    clean_phone = str(cleaned.get(phone_q["id"], "")).strip()
    if clean_phone and is_blocked(email=verified_email, phone=clean_phone):
        raise _blocked(job, company, verified_email, clean_phone)
    full_name = str(cleaned.get(name_q["id"], "")).strip()
    if len(full_name) > NAME_MAX:
        raise ValidationFailed(
            "Some answers need attention.",
            field_errors={name_q["id"]: [f"Use at most {NAME_MAX} characters."]},
        )
    flags = knockout_flags(schema, cleaned)

    # 8. candidate, application, token, email
    candidate = _upsert_candidate(
        candidate,
        email=verified_email,
        email_hash=email_hash,
        full_name=full_name,
        phone=clean_phone,
        whatsapp_opt_in=whatsapp_opt_in,
        ip=ip,
    )
    attached = {qid: [d.pk for d in docs] for qid, docs in documents.items()}
    application = _create(job, candidate, version, cleaned, attached, ip, flags)
    access.consume_form_token(form_token, job.pk, email_hash)  # LAST: a failure rolls all back
    uploads.forget_uploads([d for docs in documents.values() for d in docs])
    _send_received_email(job, candidate, application, request=request)
    return SubmitResult(
        number=application.number,
        confirmation_message=(job.confirmation_message or "").strip() or DEFAULT_CONFIRMATION,
    )


def _blocked(job, company, email: str, phone: str | None) -> _Refused:
    """The neutral refusal and its masked audit event (K03): same answer whatever matched."""
    payload = {"job_post_id": str(job.pk), "masked_email": mask_email(email)}
    if phone:
        payload["masked_phone"] = mask_phone(phone)
    return _Refused(
        access.ApplicationRefused(), "candidates.apply.refused_blacklisted", payload, company
    )


def _create(job, candidate, version, cleaned, documents, ip, flags) -> Application:
    from apps.applications.kernel import create_application

    return create_application(
        job_post=job,
        candidate=candidate,
        form_version=version,
        answers=cleaned,
        documents=documents,
        submitted_ip=ip,
        knockout_flags=flags,
        ctx=system_context(job.company, source="public"),
    )


def _upsert_candidate(
    candidate, *, email, email_hash, full_name, phone, whatsapp_opt_in, ip
) -> Candidate:
    """One row per person (by email hash). Name and phone are stored as typed, trimmed (D14);
    phone is E.164 (D05). WhatsApp opt-in is a flag with time and IP (AS-14): this submission's
    choice replaces the earlier one."""
    now = timezone.now()
    fields = {
        "full_name": full_name,
        "email": email,
        "phone": phone,
        "phone_hash": hash_phone(phone) if phone else "",
        "email_verified_at": now,
        "whatsapp_opt_in": bool(whatsapp_opt_in),
        "whatsapp_opt_in_at": now if whatsapp_opt_in else None,
        "whatsapp_opt_in_ip": ip if whatsapp_opt_in else None,
    }
    if candidate is None:
        candidate, created = Candidate.objects.get_or_create(email_hash=email_hash, defaults=fields)
        if created:
            return candidate
        candidate = Candidate.objects.select_for_update().get(pk=candidate.pk)
    for name, value in fields.items():
        if name.startswith("whatsapp_opt_in") and candidate.whatsapp_opt_in and whatsapp_opt_in:
            continue  # still opted in: keep the original time and IP
        setattr(candidate, name, value)
    candidate.save()
    return candidate


def _send_received_email(job, candidate, application, *, request) -> None:
    """The confirmation email (J01). A failure to queue it must not undo an accepted application:
    candidate can apply again to have the link re-sent (G01)."""
    try:
        with transaction.atomic():
            link = status_link_for(application)
            send_email(
                company_id=job.company_id,
                email_type="application_received",
                to=[candidate.email],
                context={
                    "candidate_name": candidate.full_name,
                    "job_title": job.title,
                    "application_number": application.number,
                    "status_link": link,
                    "sender_name": job.company.name,
                },
                sender_id=job.default_sender_id,
                application_id=application.pk,
                candidate_id=candidate.pk,
                request=request,
            )
    except Exception:  # noqa: BLE001 - never lose an application because the mail could not queue
        log.exception("candidates.apply.email_failed", application_id=str(application.pk))


RESEND_COOLDOWN_SECONDS = 600


def _resend_status_link(application_id, *, request) -> None:
    """G01: the candidate applied before; email the same status link again (never rotated).

    At most one resend per application every 10 minutes, on top of the per-email limit: pressing
    Apply in a loop (or a script) cannot turn this into a mail cannon against one inbox. A
    suppressed resend still answers ALREADY_APPLIED.
    """
    if not hit(
        f"apply:resend:{application_id}", limit=1, window_seconds=RESEND_COOLDOWN_SECONDS
    ).allowed:
        return
    with transaction.atomic():
        application = (
            Application.objects.select_related("job_post__company", "candidate")
            .filter(pk=application_id)
            .first()
        )
        if application is None:
            return
        _send_received_email(
            application.job_post, application.candidate, application, request=request
        )
        record_event(
            event_type="candidates.apply.status_link_resent",
            company=application.company,
            subject=application,
            payload={"number": application.number},
            request=request,
            source="public",
        )
