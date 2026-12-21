"""Public status endpoints (U20): the status page payload, withdraw, and the OTP reopen.

Every path carries the status token, so logs show ``<token>`` (U01 path redaction). A token that is
unknown, wrong or replaced is 404 with one body, whatever the reason. A known token still needs a
browser trusted for the candidate's email (cookie ``hrms_cd``, C10) or a code: otherwise 401
``OTP_REQUIRED`` with ``maskedEmail``.
"""

from __future__ import annotations

from rest_framework import serializers
from rest_framework.response import Response

from apps.applications.kernel import lock_application, move_stage
from apps.applications.models import Application
from apps.candidates import access
from apps.candidates.access import ProblemExtrasMixin
from apps.candidates.kernel import application_for_status_token
from apps.candidates.public_status import public_status_payload
from apps.candidates.services import otp
from apps.masters import selectors as masters
from core.errors import Conflict, NotFound
from core.masking import mask_email
from core.ratelimit import check_or_raise, client_ip
from core.tenancy import system_context
from core.views import PublicAPIView

HOUR = 3600
MISSES_PER_IP_PER_HOUR = 30  # wrong status links per address: stops guessing
WITHDRAW_REASON_MAX = 500


def application_or_404(request, token: str) -> Application:
    """The application of a status token, or 404 (same body for every kind of miss)."""
    application = application_for_status_token(token)
    if application is None:
        check_or_raise(
            f"status:miss:{client_ip(request) or 'unknown'}",
            limit=MISSES_PER_IP_PER_HOUR,
            window_seconds=HOUR,
        )
        raise NotFound("We could not find that status link.")
    return application


def require_device(request, application: Application) -> None:
    candidate = application.candidate
    access.require_trusted_device(
        request, candidate.email_hash, masked_email=mask_email(candidate.email)
    )


class StatusView(ProblemExtrasMixin, PublicAPIView):
    """``GET /api/v1/public/applications/<token>`` (CONTRACTS 8.2)."""

    def get(self, request, token):
        application = application_or_404(request, token)
        require_device(request, application)
        return Response(public_status_payload(application))


class WithdrawInputSerializer(serializers.Serializer):
    reason = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=WITHDRAW_REASON_MAX
    )


class WithdrawView(ProblemExtrasMixin, PublicAPIView):
    """``POST /api/v1/public/applications/<token>/withdraw``: ``{reason?}`` -> the status payload.

    Allowed from every open stage (not hired). A second withdraw is 409 ``ALREADY_IN_STAGE``;
    a closed application (not selected, offer declined, hired) is 409 ``STATE_NOT_ALLOWED``. The
    stage machine's own messages name internal stages, so they are replaced here.

    Not wrapped in the Idempotency-Key store (CONTRACTS 4.9 exemption, AS-206): that store keeps the
    request path for 24 hours and this path holds the raw status token. The stage machine is its own
    guard: a repeat answers ``ALREADY_IN_STAGE`` and never moves anything twice.
    """

    idempotent = False

    def post(self, request, token):
        application = application_or_404(request, token)
        require_device(request, application)
        access.require_company_active_for_write(application)
        data = WithdrawInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        reason = " ".join(data.validated_data["reason"].split())  # one line, no control runs
        try:
            from django.db import transaction

            with transaction.atomic():
                locked = lock_application(application.pk)
                move_stage(
                    application=locked,
                    to_stage="withdrawn",
                    source="candidate.withdraw",
                    ctx=system_context(application.company, source="public"),
                    reason=reason,
                    reason_source=(
                        masters.reason_source(application.company, "candidate_withdraw", reason)
                        if reason
                        else ""
                    ),
                    request=request,
                )
        except Conflict as exc:
            if exc.code == "ALREADY_IN_STAGE":
                raise Conflict(
                    "You have already withdrawn this application.", code="ALREADY_IN_STAGE"
                ) from None
            if exc.code == "STAGE_TRANSITION_NOT_ALLOWED":
                raise Conflict(
                    "This application can no longer be withdrawn.", code="STATE_NOT_ALLOWED"
                ) from None
            raise
        application = application_for_status_token(token)
        return Response(public_status_payload(application))


class StatusOtpSendView(ProblemExtrasMixin, PublicAPIView):
    """``POST .../applications/<token>/otp/send``: a code to the application's own email (never a
    typed address). A trusted browser gets ``{"trusted": true}`` and no code."""

    idempotent = False

    def post(self, request, token):
        application = application_or_404(request, token)
        candidate = application.candidate
        ip = client_ip(request)
        otp.screen_request(
            email=otp.clean_email(candidate.email),
            phone=candidate.phone or None,
            ip=ip,
            purpose="status",
            company=application.company,
            request=request,
        )
        if access.device_is_trusted(request, candidate.email_hash):
            return Response({"trusted": True})
        otp.request_otp(
            email=candidate.email,
            purpose="status",
            application=application,
            ip=ip,
            phone=candidate.phone or None,
            request=request,
            screened=True,
        )
        return Response(
            {
                "sent": True,
                "masked_email": mask_email(candidate.email),
                "resend_after_seconds": otp.RESEND_SECONDS,
                "expires_in_minutes": otp.CODE_MINUTES,
            }
        )


class StatusOtpVerifyView(ProblemExtrasMixin, PublicAPIView):
    """``POST .../applications/<token>/otp/verify``: ``{code}``; sets the trusted-device cookie."""

    idempotent = False

    def post(self, request, token):
        application = application_or_404(request, token)
        candidate = application.candidate
        code = request.data.get("code") if hasattr(request.data, "get") else None
        result = otp.verify_otp(
            email=candidate.email,
            purpose="status",
            code=str(code or ""),
            ip=client_ip(request),
            request=request,
        )
        response = Response({"verified": True, "masked_email": mask_email(candidate.email)})
        access.set_device_cookie(response, result.device_token)
        return response
