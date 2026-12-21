"""Candidate access: trusted-device cookie, apply token, form token, error classes (CONTRACTS 6.5).

No candidate has an account or a password. Proof of an email address is the 6-digit code
(``services.otp``); after it:

* a **trusted-device cookie** ``hrms_cd`` (C10, 30 days) lets the same browser skip the code for
  that email. Only the keyed hash of the cookie value is stored (``CandidateDevice``). The cookie is
  httpOnly, SameSite=Lax, Secure in production, Path ``/api/v1/public``.
* an **apply token** (2 h) proves "this email, for this job" on uploads and submit (header
  ``X-Apply-Token``).
* a **form token** is handed out with a job's detail and checked by U20 for the 8-second rule (G07).

Tokens are signed with ``JWT_SIGNING_KEY`` but each carries its **own** ``typ``; the access-token
authenticator accepts only ``typ="access"`` (and needs ``sub``/``sid``/``av``), so none of these can
ever be used as a staff token, and a token of one kind is never accepted as another.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from uuid import UUID

import jwt
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.candidates.models import CandidateDevice, UsedFormToken
from core.crypto import keyed_hash, new_token
from core.errors import Conflict, DomainError, RateLimited

# --- constants (CONTRACTS 6.5, C10, C11) ---
DEVICE_COOKIE = "hrms_cd"
DEVICE_COOKIE_PATH = "/api/v1/public"
DEVICE_TRUST_DAYS = 30
APPLY_TOKEN_HOURS = 2
FORM_TOKEN_HOURS = 2  # short-lived: the page fetches a fresh one whenever the job is loaded
APPLY_TOKEN_HEADER = "X-Apply-Token"
APPLY_TYP = "apply"
FORM_TYP = "form"
_ALGORITHM = "HS256"
_DEVICE_TOUCH_SECONDS = 3600  # last_used_at moves at most hourly: a read is not a write storm

REFUSAL_MESSAGE = "We are unable to process your application."


# --- errors -------------------------------------------------------------------------------------


class CandidateError(DomainError):
    """A domain error that may carry extra members for the problem body (``extra``, camelCased on
    the wire), e.g. ``maskedEmail`` on OTP_REQUIRED and ``retryAfter`` on OTP_RESEND_TOO_SOON."""

    extra: dict | None = None


class OtpRequired(CandidateError):
    http_status = 401
    code = "OTP_REQUIRED"
    title = "Email verification needed"

    def __init__(self, detail: str = "", *, masked_email: str | None = None) -> None:
        super().__init__(detail or "Please verify your email address to continue.")
        self.extra = {"masked_email": masked_email} if masked_email else None


class OtpInvalid(CandidateError):
    http_status = 400
    code = "OTP_INVALID"
    title = "That code is not correct"


class OtpExpired(CandidateError):
    http_status = 400
    code = "OTP_EXPIRED"
    title = "That code has expired"


class OtpTooManyAttempts(CandidateError):
    http_status = 429
    code = "OTP_TOO_MANY_ATTEMPTS"
    title = "Too many wrong codes"


class OtpResendTooSoon(RateLimited):
    code = "OTP_RESEND_TOO_SOON"
    title = "Please wait before asking for another code"

    def __init__(self, retry_after: int) -> None:
        super().__init__(
            f"Please wait {retry_after} seconds before asking for another code.",
            retry_after=retry_after,
        )
        self.extra = {"retry_after": retry_after}


class ApplicationRefused(CandidateError):
    """The neutral blacklist refusal. The reason is never shown (K01-K03)."""

    http_status = 403
    code = "APPLICATION_REFUSED"
    title = "Application cannot be accepted"

    def __init__(self) -> None:
        super().__init__(REFUSAL_MESSAGE)


class ApplyTokenInvalid(CandidateError):
    http_status = 400  # U20 brief: a token for another job or company is a bad request
    code = "APPLY_TOKEN_INVALID"
    title = "Verification has expired"

    def __init__(self) -> None:
        super().__init__("Your email verification has expired. Please verify your email again.")


class JobNotAccepting(CandidateError):
    http_status = 409
    code = "JOB_NOT_ACCEPTING"
    title = "Not accepting applications"

    def __init__(self) -> None:
        super().__init__("This job is not accepting applications.")


class FormTokenInvalid(CandidateError):
    http_status = 400
    code = "FORM_TOKEN_INVALID"
    title = "This form has expired"

    def __init__(self) -> None:
        super().__init__(
            "This form has expired or was already sent. Reload the page and try again."
        )


class SubmittedTooFast(CandidateError):
    """G07: a form submitted less than 8 seconds after it was handed out."""

    http_status = 400
    code = "SUBMITTED_TOO_FAST"
    title = "Please take a moment"

    def __init__(self) -> None:
        super().__init__(
            "That was very quick. Please check your answers, wait a few seconds and send again."
        )


class PayloadTooLarge(CandidateError):
    http_status = 413
    code = "PAYLOAD_TOO_LARGE"
    title = "That is too large"


def require_company_active_for_write(application) -> None:
    """Decision 7 / AS-265: a deactivated company's status pages stay readable, but the candidate
    may no longer change anything on an open application (withdraw, offer reply, document upload or
    submit, interview reply). Called by every public write view right after the trusted-device
    check, so an untrusted browser learns nothing about the company."""
    if application.company.status != "active":
        raise Conflict(
            "This employer is not taking changes to applications at the moment.",
            code="COMPANY_INACTIVE",
        )


def require_body_size(request, limit_bytes: int) -> None:
    """Refuse a request whose declared body is over ``limit_bytes`` before it is read (413). A
    missing or malformed ``Content-Length`` is treated as too large for a write."""
    raw = request.META.get("CONTENT_LENGTH", "")
    try:
        length = int(raw)
    except (TypeError, ValueError):
        length = limit_bytes + 1
    if length > limit_bytes:
        raise PayloadTooLarge("That request is too large.")


class ProblemExtrasMixin:
    """Put before ``PublicAPIView``: copies ``exc.extra`` into the problem+json body."""

    def handle_exception(self, exc):  # type: ignore[no-untyped-def]
        response = super().handle_exception(exc)  # type: ignore[misc]
        extra = getattr(exc, "extra", None)
        if extra and isinstance(getattr(response, "data", None), dict):
            response.data.update(extra)
        return response


# --- trusted device -----------------------------------------------------------------------------


def _device_hash(raw: str) -> str:
    return keyed_hash(raw, purpose="device")


def issue_device(email_hash: str) -> str:
    """Create a 30-day trusted device for this email and return the raw cookie value (once)."""
    raw = new_token()
    now = timezone.now()
    CandidateDevice.objects.create(
        email_hash=email_hash,
        token_hash=_device_hash(raw),
        expires_at=now + dt.timedelta(days=DEVICE_TRUST_DAYS),
        last_used_at=now,
    )
    return raw


def set_device_cookie(response, raw: str) -> None:
    """The cookie of C10: httpOnly, SameSite=Lax, Secure where ``AUTH_COOKIE_SECURE`` (prod)."""
    response.set_cookie(
        DEVICE_COOKIE,
        raw,
        max_age=DEVICE_TRUST_DAYS * 86400,
        path=DEVICE_COOKIE_PATH,
        secure=bool(settings.AUTH_COOKIE_SECURE),
        httponly=True,
        samesite="Lax",
    )


def clear_device_cookie(response) -> None:
    response.delete_cookie(DEVICE_COOKIE, path=DEVICE_COOKIE_PATH, samesite="Lax")


def device_is_trusted(request, email_hash: str) -> bool:
    """True when the request carries a live ``hrms_cd`` cookie issued for exactly this email."""
    raw = request.COOKIES.get(DEVICE_COOKIE, "") if request is not None else ""
    if not raw or len(raw) > 200 or not email_hash:
        return False
    now = timezone.now()
    device = CandidateDevice.objects.filter(
        token_hash=_device_hash(raw), email_hash=email_hash, expires_at__gt=now
    ).first()
    if device is None:
        return False
    if device.last_used_at is None or (
        (now - device.last_used_at).total_seconds() > _DEVICE_TOUCH_SECONDS
    ):
        CandidateDevice.objects.filter(pk=device.pk).update(last_used_at=now)
    return True


def require_trusted_device(request, email_hash: str, *, masked_email: str | None = None) -> None:
    """Raise 401 ``OTP_REQUIRED`` (with ``maskedEmail`` when given) unless this browser is trusted
    for the email. Status endpoints (U20) call this after resolving the status token."""
    if not device_is_trusted(request, email_hash):
        raise OtpRequired(masked_email=masked_email)


# --- signed tokens (own typ each, never an access token) ----------------------------------------


def _key() -> str:
    key = settings.JWT_SIGNING_KEY
    if not key:
        raise ImproperlyConfigured("JWT_SIGNING_KEY is not set — copy .env.example")
    return key


def issue_apply_token(email_hash: str, job_id) -> str:
    """Two hours, bound to the email hash and the job."""
    now = timezone.now()
    claims = {
        "typ": APPLY_TYP,
        "eh": email_hash,
        "job": str(job_id),
        "iat": int(now.timestamp()),
        "exp": int((now + dt.timedelta(hours=APPLY_TOKEN_HOURS)).timestamp()),
    }
    return jwt.encode(claims, _key(), algorithm=_ALGORITHM)


def read_apply_token(raw: str, *, job_id=None) -> tuple[str, UUID]:
    """``(email_hash, job_id)`` of a valid apply token, else ``APPLY_TOKEN_INVALID``. When
    ``job_id`` is given the token must have been issued for that very job."""
    if not raw or not isinstance(raw, str) or len(raw) > 2000:
        raise ApplyTokenInvalid()
    try:
        claims = jwt.decode(
            raw,
            _key(),
            algorithms=[_ALGORITHM],
            options={"require": ["exp", "iat", "typ", "eh", "job"]},
        )
        if claims["typ"] != APPLY_TYP:
            raise ApplyTokenInvalid()
        token_job = UUID(str(claims["job"]))
        email_hash = str(claims["eh"])
    except (jwt.InvalidTokenError, ValueError, TypeError):
        raise ApplyTokenInvalid() from None
    if job_id is not None and token_job != UUID(str(job_id)):
        raise ApplyTokenInvalid()
    return email_hash, token_job


def apply_token_from_request(request, *, job_id=None) -> tuple[str, UUID]:
    """Read the ``X-Apply-Token`` header (U20 endpoints)."""
    return read_apply_token(request.META.get("HTTP_X_APPLY_TOKEN", ""), job_id=job_id)


@dataclass(frozen=True)
class FormToken:
    job_id: UUID
    issued_at: dt.datetime
    jti: str


def issue_form_token(job_id) -> str:
    """Signed ``{jobId, issuedAt, jti}`` handed out with a job's detail (U20: no submit under 8 s,
    and single use through ``consume_form_token``). Two hours; each load of the job gets a
    new one."""
    now = timezone.now()
    claims = {
        "typ": FORM_TYP,
        "jti": new_token(16),
        "job": str(job_id),
        "iat": int(now.timestamp()),
        "exp": int((now + dt.timedelta(hours=FORM_TOKEN_HOURS)).timestamp()),
    }
    return jwt.encode(claims, _key(), algorithm=_ALGORITHM)


def read_form_token(raw: str) -> FormToken | None:
    """The token's job, issue time and id, or ``None`` if missing, forged, expired or another kind.
    Reading does not spend it."""
    if not raw or not isinstance(raw, str) or len(raw) > 2000:
        return None
    try:
        claims = jwt.decode(
            raw,
            _key(),
            algorithms=[_ALGORITHM],
            options={"require": ["exp", "iat", "typ", "job", "jti"]},
        )
        if claims["typ"] != FORM_TYP or not isinstance(claims["jti"], str):
            return None
        return FormToken(
            job_id=UUID(str(claims["job"])),
            issued_at=dt.datetime.fromtimestamp(int(claims["iat"]), tz=dt.UTC),
            jti=claims["jti"][:64],
        )
    except (jwt.InvalidTokenError, ValueError, TypeError):
        return None


def consume_form_token(raw: str, job_id, email_hash: str) -> FormToken:
    """Spend a form token on a submit: it must be valid, issued for ``job_id``, and not used before.
    The jti is recorded (unique row) with the verified ``email_hash`` that used it, so a replayed or
    shared token is refused (``FORM_TOKEN_INVALID``).

    Call it **last inside the submit transaction** (after validation): a failed submit rolls the row
    back and the same token can be used for the retry."""
    token = read_form_token(raw)
    if token is None or token.job_id != UUID(str(job_id)) or not email_hash:
        raise FormTokenInvalid()
    try:
        with transaction.atomic():
            UsedFormToken.objects.create(jti=token.jti, job_id=token.job_id, email_hash=email_hash)
    except IntegrityError:
        raise FormTokenInvalid() from None
    return token
