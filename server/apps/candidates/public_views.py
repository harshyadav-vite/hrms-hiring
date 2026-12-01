"""Public candidate endpoints (CONTRACTS 6): OTP, and (checkpoint 3) the careers API.

No authentication, never a company context. ``otp/send`` and ``otp/verify`` are exempt from the
idempotency header (CONTRACTS 4.9) and protected by their own limits (``services.otp``).
"""

from __future__ import annotations

from rest_framework.response import Response

from apps.candidates import access, selectors
from apps.candidates.access import ProblemExtrasMixin
from apps.candidates.kernel import application_for_status_token
from apps.candidates.serializers import OtpSendInputSerializer, OtpVerifyInputSerializer
from apps.candidates.services import otp
from core.errors import NotFound
from core.masking import mask_email
from core.normalize import email_hash
from core.ratelimit import client_ip
from core.views import PublicAPIView


def _resolve_target(data: dict):
    """The (email, phone, job, application) a request is about. Unknown job or status link: 404."""
    if data["purpose"] == "apply":
        job = selectors.reachable_job_by_id(data["job_id"])
        if job is None:
            raise NotFound("We could not find that job.")
        return data["email"].strip(), (data.get("phone") or "").strip() or None, job, None
    application = application_for_status_token(data["token"].strip())
    if application is None:
        raise NotFound("We could not find that status link.")
    candidate = application.candidate
    return candidate.email, candidate.phone or None, None, application


class OtpSendView(ProblemExtrasMixin, PublicAPIView):
    """``POST /api/v1/public/otp/send``.

    A browser already trusted for this email gets ``{"trusted": true, "applyToken"?}`` and no code.
    Anyone else gets ``{"sent": true, "maskedEmail", "resendAfterSeconds",
    "expiresInMinutes"}``; the answer is the same whether or not the person has applied before.
    """

    idempotent = False

    def post(self, request):
        data = OtpSendInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data
        email, phone, job, application = _resolve_target(values)
        purpose = values["purpose"]
        ip = client_ip(request)
        company = job.company if job is not None else application.company

        otp.screen_request(
            email=otp.clean_email(email),
            phone=phone,
            ip=ip,
            purpose=purpose,
            company=company,
            request=request,
        )
        eh = email_hash(email)
        if access.device_is_trusted(request, eh):
            body: dict = {"trusted": True}
            if job is not None:
                if not selectors.job_accepting(job):
                    raise access.JobNotAccepting()
                body["apply_token"] = access.issue_apply_token(eh, job.pk)
            return Response(body)

        otp.request_otp(
            email=email,
            purpose=purpose,
            job=job,
            application=application,
            ip=ip,
            phone=phone,
            request=request,
            screened=True,
        )
        return Response(
            {
                "sent": True,
                "masked_email": mask_email(email),
                "resend_after_seconds": otp.RESEND_SECONDS,
                "expires_in_minutes": otp.CODE_MINUTES,
            }
        )


class OtpVerifyView(ProblemExtrasMixin, PublicAPIView):
    """``POST /api/v1/public/otp/verify``: sets the trusted-device cookie; returns the apply
    token for purpose ``apply``. The cookie value is never in the body."""

    idempotent = False

    def post(self, request):
        data = OtpVerifyInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data
        email, _phone, job, _application = _resolve_target(values)
        result = otp.verify_otp(
            email=email,
            purpose=values["purpose"],
            code=values["code"],
            ip=client_ip(request),
            job=job,
            request=request,
        )
        body: dict = {"verified": True, "masked_email": mask_email(email)}
        if result.apply_token:
            body["apply_token"] = result.apply_token
        response = Response(body)
        access.set_device_cookie(response, result.device_token)
        return response
