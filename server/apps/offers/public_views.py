"""Candidate endpoints of the offer (U27 C3), all under the status link:

GET  applications/<token>/offer           the ``offer`` section payload
GET  applications/<token>/offer/pdf       the letter (inline; ``?download=1`` = attachment), logged
POST applications/<token>/offer/accept    {accept: true, fullName}
POST applications/<token>/offer/decline   {reason?}

Same gate as the status page: the token finds the application (an unknown token is one 404,
whatever the reason) and the browser must be trusted for the candidate's email (cookie
``hrms_cd``), else 401 ``OTP_REQUIRED``. The letter always comes from the application behind the
token. Writes are outside the Idempotency-Key store (``idempotent = False``): that store keeps the
request path for 24 hours and the path holds the raw status token; the offer state machine is the
guard instead (a second answer is 409 ``OFFER_NOT_OPEN``).
"""

from __future__ import annotations

from rest_framework import serializers
from rest_framework.response import Response

from apps.applications.models import Application
from apps.candidates import access
from apps.candidates.access import ProblemExtrasMixin
from apps.candidates.kernel import application_for_status_token
from apps.offers import candidate_service
from core import storage
from core.errors import NotFound
from core.masking import mask_email
from core.ratelimit import check_or_raise, client_ip
from core.views import PublicAPIView

HOUR = 3600
MISSES_PER_IP_PER_HOUR = 30  # wrong status links per address: stops guessing


def application_or_404(request, token: str) -> Application:
    application = application_for_status_token(token)
    if application is None:
        check_or_raise(
            f"offer:miss:{client_ip(request) or 'unknown'}",
            limit=MISSES_PER_IP_PER_HOUR,
            window_seconds=HOUR,
        )
        raise NotFound("We could not find that status link.")
    return application


def trusted_application(request, token: str) -> Application:
    application = application_or_404(request, token)
    candidate = application.candidate
    access.require_trusted_device(
        request, candidate.email_hash, masked_email=mask_email(candidate.email)
    )
    return application


class _Base(ProblemExtrasMixin, PublicAPIView):
    idempotent = False


class OfferSectionView(_Base):
    def get(self, request, token):
        application = trusted_application(request, token)
        payload = candidate_service.section(application)
        if payload is None:
            raise NotFound("There is no offer letter yet.")
        return Response(payload)


class OfferPdfView(_Base):
    """The letter through the audited core response (``offers.letter.viewed`` /
    ``document.downloaded``)."""

    def get(self, request, token):
        application = trusted_application(request, token)
        letter = candidate_service.letter_for_pdf(application)
        download = request.query_params.get("download") in ("1", "true")
        return storage.file_response(
            letter.pdf,
            disposition="attachment" if download else "inline",
            request=request,
            event_type="document.downloaded" if download else "offers.letter.viewed",
        )


class AcceptInputSerializer(serializers.Serializer):
    accept = serializers.BooleanField(required=False, default=False)
    full_name = serializers.CharField(
        required=False, allow_blank=True, trim_whitespace=False, max_length=1000, default=""
    )


class AcceptView(_Base):
    def post(self, request, token):
        application = trusted_application(request, token)
        access.require_company_active_for_write(application)
        data = AcceptInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        payload = candidate_service.accept(
            application,
            accepted=data.validated_data["accept"],
            full_name=data.validated_data["full_name"],
            request=request,
        )
        return Response(payload)


class DeclineInputSerializer(serializers.Serializer):
    reason = serializers.CharField(
        required=False, allow_blank=True, trim_whitespace=False, max_length=5000, default=""
    )


class DeclineView(_Base):
    def post(self, request, token):
        application = trusted_application(request, token)
        access.require_company_active_for_write(application)
        data = DeclineInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        payload = candidate_service.decline(
            application, reason=data.validated_data["reason"], request=request
        )
        return Response(payload)
