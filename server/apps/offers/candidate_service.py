"""The candidate's side of the offer (U27 C3): the ``offer`` status section, the letter itself,
Accept and Decline.

Every function takes the ``Application`` found by the status token (the views check the token and
the trusted device first) and never a client-supplied letter id: the letter is always the one the
application has. Payloads list their fields by hand; the candidate never sees who released the
letter, who verified a document, the template, the negotiated salary or any pay.

* **Accept** needs the box ticked and the typed name equal to the candidate's own name (trimmed,
  case-insensitive, whitespace squeezed). The time, IP and typed name are stored on the letter
  (I06). The application moves to Hired (the kernel counts ``job.hired_count``), the hiring
  manager is notified, and when ``hired_count`` reaches ``openings`` the manager and the HR admin
  are notified once (F04, no auto-close). The hiring record is made in the background (C4).
* **Decline** (reason optional) moves to Offer declined and notifies the manager.
* Past accept-by the candidate can still respond (I05): ``overdue`` is always false here.

The state machine is the guard against doubles (public writes are outside the idempotency store
because the path holds the raw status token): a second answer is 409 ``OFFER_NOT_OPEN``.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

import structlog
from django.db import transaction
from django.utils import timezone

from apps.applications.kernel import lock_application, move_stage
from apps.masters import selectors as masters
from apps.notifications.selectors import users_with_permission
from apps.notifications.services.notify import notify
from apps.offers.models import OfferLetter
from apps.offers.tasks import generate_hiring_record
from core import ratelimit
from core.errors import Conflict, NotFound, ValidationFailed
from core.events import record_event
from core.jobs import enqueue_on_commit
from core.ratelimit import client_ip
from core.tenancy import system_context

log = structlog.get_logger("hrms.offers")

OFFER_NOT_OPEN = "OFFER_NOT_OPEN"
ANSWER_ATTEMPTS_PER_HOUR = 12
REASON_MAX = 500
DOCUMENT_PATH = "offer/pdf"  # relative to the status API of the token; the page builds the URL


def _current(application) -> OfferLetter | None:
    """What the candidate is shown: the newest letter that was not superseded."""
    return (
        OfferLetter.objects.filter(application=application)
        .exclude(state="superseded")
        .order_by("-created_at", "-id")
        .first()
    )


def can_respond(application, letter: OfferLetter | None) -> bool:
    return bool(
        letter is not None
        and letter.state == "released"
        and application.is_open
        and application.stage == "offer"
        and application.company.status == "active"  # AS-281
    )


def pdf_available(application, letter: OfferLetter) -> bool:
    """A withdrawn letter is gone for the candidate; so is an unanswered one on an application that
    staff rejected or the candidate withdrew (AS-242). Accepted and declined letters stay."""
    if letter.state == "withdrawn":
        return False
    return not (letter.state == "released" and not application.is_open)


def public_offer_payload(application, letter: OfferLetter) -> dict[str, Any]:
    """The ``offer`` status section. Fields listed by hand; ``overdue`` is false for the candidate
    whatever the date (I05); nothing about who released it."""
    return {
        "state": letter.state,
        "reference_no": letter.reference_no,
        "designation": letter.designation,
        "joining_date": letter.joining_date,
        "accept_by": letter.accept_by,
        "overdue": False,
        "document_path": DOCUMENT_PATH if pdf_available(application, letter) else None,
        "can_respond": can_respond(application, letter),
    }


def section(application) -> dict[str, Any] | None:
    """The status page provider: ``None`` until a letter exists."""
    letter = _current(application)
    return None if letter is None else public_offer_payload(application, letter)


def letter_for_pdf(application) -> OfferLetter:
    """The letter whose PDF the candidate may open: the one shown (never a withdrawn, an older
    superseded or an unanswered one of a closed application)."""
    letter = _current(application)
    if letter is None or not pdf_available(application, letter):
        raise NotFound("There is no offer letter to show.")
    return letter


# --- answers -------------------------------------------------------------------------------------


def _norm_name(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or ""))
    return re.sub(r"\s+", " ", text).strip().casefold()


def _throttle(application) -> None:
    ratelimit.check_or_raise(
        f"offer:answer:{application.pk}", limit=ANSWER_ATTEMPTS_PER_HOUR, window_seconds=3600
    )


def _open_letter(application) -> OfferLetter:
    """The released letter under the application lock, or ``OFFER_NOT_OPEN``."""
    locked = lock_application(application.pk)
    letter = (
        OfferLetter.objects.select_for_update().filter(application=locked, state="released").first()
    )
    if letter is None or locked.stage != "offer" or not locked.is_open:
        raise Conflict(
            "This offer is no longer open for a response. It may have been withdrawn, revised "
            "or already answered.",
            code=OFFER_NOT_OPEN,
        )
    return letter


def _recipients(application, letter: OfferLetter) -> list:
    job = application.job_post
    ids = [job.hiring_manager_id, letter.released_by_id]
    return [i for i in dict.fromkeys(ids) if i]


def _link(application) -> str:
    return f"/c/{application.company.slug}/applicants/{application.pk}?tab=offer"


def accept(application, *, accepted: bool, full_name: str, request=None) -> dict[str, Any]:
    """Accept the open offer (I06). Returns the new ``offer`` section."""
    if accepted is not True:
        raise ValidationFailed(
            "Tick the box to accept the offer.",
            field_errors={"accept": ["Tick the box to accept the offer."]},
        )
    typed = re.sub(r"\s+", " ", str(full_name or "")).strip()
    if not typed:
        raise ValidationFailed(
            "Type your full name to accept the offer.",
            field_errors={"fullName": ["Type your full name."]},
        )
    if len(typed) > 200:
        raise ValidationFailed(
            "Please correct the highlighted fields.",
            field_errors={"fullName": ["Use 200 characters or fewer."]},
        )
    _throttle(application)

    with transaction.atomic():
        letter = _open_letter(application)
        locked = letter.application
        candidate = locked.candidate
        if _norm_name(typed) != _norm_name(candidate.full_name):
            raise ValidationFailed(
                "The name you typed does not match the name on your application.",
                field_errors={"fullName": ["Type your name exactly as you applied."]},
            )
        letter.state = "accepted"
        letter.responded_at = timezone.now()
        letter.responded_ip = client_ip(request) if request is not None else None
        letter.accepted_name = typed
        letter.save(
            update_fields=["state", "responded_at", "responded_ip", "accepted_name", "updated_at"]
        )
        ctx = system_context(locked.company, source="public")
        move_stage(
            application=locked,
            to_stage="hired",
            source="offers.accept",
            ctx=ctx,
            request=request,
        )
        record_event(
            event_type="offers.letter.accepted",
            company=locked.company,
            subject=letter,
            request=request,
            source="public",
            payload={
                "before": {"stage": "offer", "offer": "released"},
                "after": {"stage": "hired", "offer": "accepted"},
                "reference_no": letter.reference_no,
                "application_id": str(locked.pk),
            },
        )
        job = locked.job_post
        job.refresh_from_db(fields=["hired_count", "openings"])
        notify(
            company_id=locked.company_id,
            user_ids=_recipients(locked, letter),
            type="offer.accepted",
            title=f"{candidate.full_name} accepted the offer",
            body=f"{locked.number} accepted offer letter {letter.reference_no} for {job.title}.",
            link=_link(locked),
            dedupe_key=f"offer-accepted:{letter.pk}",
        )
        if job.hired_count == job.openings:  # F04: tell, never close
            audience = list(
                dict.fromkeys(
                    [
                        *([job.hiring_manager_id] if job.hiring_manager_id else []),
                        *users_with_permission(locked.company_id, "hiring_record.view"),
                    ]
                )
            )
            notify(
                company_id=locked.company_id,
                user_ids=audience,
                type="job.openings_filled",
                title=f"All openings are filled for {job.title}",
                body=f"{job.hired_count} of {job.openings} openings are filled. "
                "The job stays open until you close it.",
                link=f"/c/{locked.company.slug}/jobs/{job.pk}",
                dedupe_key=f"openings-filled:{job.pk}:{job.hired_count}",
            )
        enqueue_on_commit(generate_hiring_record, application_id=str(locked.pk))
    fresh = letter.__class__.objects.get(pk=letter.pk)
    application.refresh_from_db()
    return public_offer_payload(application, fresh)


def decline(application, *, reason: str = "", request=None) -> dict[str, Any]:
    """Decline the open offer; the reason is optional. Returns the new ``offer`` section."""
    clean = re.sub(r"\s+", " ", str(reason or "")).strip()
    if len(clean) > REASON_MAX:
        raise ValidationFailed(
            "Please correct the highlighted fields.",
            field_errors={"reason": [f"Use {REASON_MAX} characters or fewer."]},
        )
    _throttle(application)
    with transaction.atomic():
        letter = _open_letter(application)
        locked = letter.application
        letter.state = "declined"
        letter.responded_at = timezone.now()
        letter.responded_ip = client_ip(request) if request is not None else None
        letter.response_reason = clean
        letter.save(
            update_fields=["state", "responded_at", "responded_ip", "response_reason", "updated_at"]
        )
        move_stage(
            application=locked,
            to_stage="offer_declined",
            source="offers.decline",
            ctx=system_context(locked.company, source="public"),
            request=request,
        )
        record_event(
            event_type="offers.letter.declined",
            company=locked.company,
            subject=letter,
            request=request,
            source="public",
            payload={
                "before": {"stage": "offer", "offer": "released"},
                "after": {"stage": "offer_declined", "offer": "declined"},
                "reference_no": letter.reference_no,
                "application_id": str(locked.pk),
                "has_reason": bool(clean),
                # no reason given: the key is left out (AS-274)
                **(
                    {"reason_source": masters.reason_source(locked.company, "offer_decline", clean)}
                    if clean
                    else {}
                ),
            },
        )
        notify(
            company_id=locked.company_id,
            user_ids=_recipients(locked, letter),
            type="offer.declined",
            title=f"{locked.candidate.full_name} declined the offer",
            body=f"{locked.number} declined offer letter {letter.reference_no}.",
            link=_link(locked),
            dedupe_key=f"offer-declined:{letter.pk}",
        )
    fresh = letter.__class__.objects.get(pk=letter.pk)
    application.refresh_from_db()
    return public_offer_payload(application, fresh)
