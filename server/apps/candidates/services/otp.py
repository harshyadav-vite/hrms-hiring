"""Email one-time codes for candidates (C11, K01-K03, AS-03).

Limits, exactly as decided and nowhere else: a 6-digit code valid 10 minutes with 5 tries, a
new code only after 60 seconds, at most 5 codes per email and 20 per IP per hour.

Order of checks in ``request_otp`` (each refusal stops everything after it):

1. the **IP budget** is spent first, on every attempt, so nobody can probe the blacklist faster than
   20 addresses an hour from one address;
2. the **blacklist** (email and phone, normalised, all companies): refused with the neutral message,
   nothing is sent, the attempt is logged with the masked email only;
3. the 60-second resend rule, then the per-email hourly budget;
4. a fresh code replaces any earlier unconsumed one, is stored only as a keyed hash and goes out
   through ``core.messaging.send_email``.

The code is never logged, never put in an event, never returned by the API.
"""

from __future__ import annotations

import datetime as dt
import hmac
import math
import secrets
from dataclasses import dataclass

import structlog
from django.db import connection, transaction
from django.db.models import F
from django.utils import timezone

from apps.blacklist.selectors import is_blocked
from apps.candidates import access
from apps.candidates.models import EmailOtp
from core.crypto import keyed_hash
from core.errors import ValidationFailed
from core.events import record_event
from core.masking import mask_email, mask_phone
from core.messaging import send_email
from core.normalize import email_hash, normalize_email
from core.ratelimit import check_or_raise

log = structlog.get_logger("hrms.candidates.otp")

CODE_DIGITS = 6
CODE_MINUTES = 10
MAX_ATTEMPTS = 5
RESEND_SECONDS = 60
MAX_PER_EMAIL_PER_HOUR = 5
MAX_PER_IP_PER_HOUR = 20
HOUR = 3600


@dataclass(frozen=True)
class VerifyResult:
    """``device_token`` is the raw ``hrms_cd`` cookie value (the view sets the cookie; it is
    never in a JSON body). ``apply_token`` is set for purpose ``apply`` with a job."""

    device_token: str
    apply_token: str | None = None


def hash_code(code: str) -> str:
    return keyed_hash(code, purpose="otp")


def _new_code() -> str:
    return f"{secrets.randbelow(10**CODE_DIGITS):0{CODE_DIGITS}d}"


def clean_email(raw: str) -> str:
    """The email as typed, trimmed; refuses anything that is not a plain address."""
    value = (raw or "").strip()
    local, sep, domain = value.rpartition("@")
    if (
        not sep
        or not local
        or "." not in domain
        or len(value) > 254
        or any(c.isspace() for c in value)
    ):
        raise ValidationFailed(
            "Enter a valid email address.", field_errors={"email": ["Enter a valid email address."]}
        )
    normalize_email(value)  # refuses an address whose international domain cannot be encoded
    return value


def screen_request(
    *, email: str, phone: str | None, ip: str | None, purpose: str, company=None, request=None
) -> None:
    """Steps 1 and 2: the IP budget, then the blacklist (RATE_LIMITED / APPLICATION_REFUSED)."""
    check_or_raise(f"otp:ip:{ip or 'unknown'}", limit=MAX_PER_IP_PER_HOUR, window_seconds=HOUR)
    if is_blocked(email=email, phone=phone or None):
        payload = {"purpose": purpose, "masked_email": mask_email(email)}
        if phone:
            payload["masked_phone"] = mask_phone(phone)
        record_event(
            event_type="candidates.otp.refused_blacklisted",
            company=company,
            payload=payload,
            request=request,
            source="public",
        )
        log.info("candidates.otp.refused_blacklisted", purpose=purpose)
        raise access.ApplicationRefused()


def request_otp(
    *,
    email: str,
    purpose: str,
    job=None,
    application=None,
    ip: str | None,
    phone: str | None = None,
    request=None,
    screened: bool = False,
) -> None:
    """Send a code to ``email``. ``purpose`` ``apply`` needs a job that is accepting applications;
    ``status`` needs the application whose status link was opened (the code goes to the
    application's own email: the caller passes it). Set ``screened`` when ``screen_request``
    already ran."""
    from apps.candidates import selectors

    if purpose not in ("apply", "status"):
        raise ValidationFailed("Unknown purpose.", field_errors={"purpose": ["Unknown purpose."]})
    email = clean_email(email)
    if purpose == "apply":
        if job is None:
            raise ValidationFailed("A job is required.", field_errors={"jobId": ["Required."]})
        if not selectors.job_accepting(job):
            raise access.JobNotAccepting()
        company = job.company
        sender_id = job.default_sender_id
    else:
        if application is None:
            raise ValidationFailed(
                "A status link is required.", field_errors={"token": ["Required."]}
            )
        company = application.company
        sender_id = application.job_post.default_sender_id

    if not screened:
        screen_request(
            email=email, phone=phone, ip=ip, purpose=purpose, company=company, request=request
        )

    eh = email_hash(email)
    code = _new_code()
    with transaction.atomic():
        # One send at a time per address: two simultaneous requests would otherwise both pass the
        # 60-second rule and leave two live codes. The second waits here, then sees the first's row.
        _lock_address(eh)
        now = timezone.now()
        latest = (
            EmailOtp.objects.filter(email_hash=eh, purpose=purpose)
            .order_by("-created_at", "-id")
            .values_list("created_at", flat=True)
            .first()
        )
        if latest is not None:
            wait = RESEND_SECONDS - (now - latest).total_seconds()
            if wait > 0:
                raise access.OtpResendTooSoon(max(1, math.ceil(wait)))
        check_or_raise(f"otp:email:{eh}", limit=MAX_PER_EMAIL_PER_HOUR, window_seconds=HOUR)

        # A new send kills the previous unconsumed code for this email and purpose.
        EmailOtp.objects.filter(email_hash=eh, purpose=purpose, consumed_at__isnull=True).update(
            consumed_at=now
        )
        EmailOtp.objects.create(
            email_hash=eh,
            purpose=purpose,
            code_hash=hash_code(code),
            expires_at=now + dt.timedelta(minutes=CODE_MINUTES),
            ip=ip,
        )
        send_email(
            company_id=company.pk,
            email_type="otp_code",
            to=[email],
            context={"code": code, "minutes": str(CODE_MINUTES)},
            sender_id=sender_id,
            application_id=application.pk if application is not None else None,
            request=request,
        )
        record_event(
            event_type="candidates.otp.sent",
            company=company,
            payload={"purpose": purpose, "masked_email": mask_email(email)},
            request=request,
            source="public",
        )


def _lock_address(eh: str) -> None:
    """Transaction-scoped advisory lock on this address (released at commit or rollback)."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", [f"otp-send:{eh}"])


def verify_otp(
    *, email: str, purpose: str, code: str, ip: str | None, job=None, request=None
) -> VerifyResult:
    """Check a code. Success consumes it, creates the 30-day trusted device and (purpose
    ``apply`` with a job) the apply token. Failure raises OTP_INVALID / OTP_EXPIRED /
    OTP_TOO_MANY_ATTEMPTS; a wrong code spends one of the 5 tries (the count is saved before
    the error is raised)."""
    from apps.candidates import selectors

    if purpose not in ("apply", "status"):
        raise ValidationFailed("Unknown purpose.", field_errors={"purpose": ["Unknown purpose."]})
    email = clean_email(email)
    eh = email_hash(email)
    code = (code or "").strip()
    if not (len(code) == CODE_DIGITS and code.isdigit()):
        raise ValidationFailed(
            "Enter the 6-digit code.", field_errors={"code": ["Enter the 6-digit code."]}
        )
    if job is not None and not selectors.job_accepting(job):
        raise access.JobNotAccepting()

    outcome = _consume(eh, purpose, code)  # commits attempt counts even when it ends in an error
    if outcome == "expired":
        raise access.OtpExpired("That code has expired. Ask for a new one.")
    if outcome == "too_many":
        raise access.OtpTooManyAttempts("Too many wrong codes. Ask for a new code and try again.")
    if outcome != "ok":
        raise access.OtpInvalid("That code is not correct. Check it and try again.")

    # The address may have been blocked between sending and verifying.
    if is_blocked(email=email):
        record_event(
            event_type="candidates.otp.refused_blacklisted",
            company=job.company if job is not None else None,
            payload={"purpose": purpose, "masked_email": mask_email(email), "at": "verify"},
            request=request,
            source="public",
        )
        raise access.ApplicationRefused()

    device_token = access.issue_device(eh)
    apply_token = access.issue_apply_token(eh, job.pk) if (purpose == "apply" and job) else None
    record_event(
        event_type="candidates.otp.verified",
        company=job.company if job is not None else None,
        payload={"purpose": purpose, "masked_email": mask_email(normalize_email(email))},
        request=request,
        source="public",
    )
    return VerifyResult(device_token=device_token, apply_token=apply_token)


def _consume(eh: str, purpose: str, code: str) -> str:
    """Locked check of the newest code. Returns ok | invalid | expired | too_many."""
    now = timezone.now()
    with transaction.atomic():
        otp = (
            EmailOtp.objects.select_for_update()
            .filter(email_hash=eh, purpose=purpose, consumed_at__isnull=True)
            .order_by("-created_at", "-id")
            .first()
        )
        if otp is None:
            return "invalid"  # never asked, already used or replaced: same answer
        if otp.attempts >= MAX_ATTEMPTS:
            return "too_many"
        if now >= otp.expires_at:
            return "expired"
        if hmac.compare_digest(otp.code_hash, hash_code(code)):
            otp.consumed_at = now
            otp.save(update_fields=["consumed_at", "updated_at"])
            return "ok"
        EmailOtp.objects.filter(pk=otp.pk).update(attempts=F("attempts") + 1)
        return "invalid"
