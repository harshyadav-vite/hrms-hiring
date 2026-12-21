"""Public interview endpoints for the candidate status page (CONTRACTS 6).

Reached with the status token in the path **and** the trusted-device cookie, like every status
endpoint: an unknown or replaced token is 404 (the same answer for "never existed" and "expired"),
an untrusted browser is 401 ``OTP_REQUIRED``. Payloads list their fields explicitly.
"""

from __future__ import annotations

from django.http import HttpResponse
from rest_framework.response import Response

from apps.candidates import access
from apps.candidates.access import ProblemExtrasMixin
from apps.candidates.kernel import application_for_status_token
from apps.interviews import emails, selectors
from apps.interviews.models import Interview
from apps.interviews.serializers import DeclineInputSerializer
from apps.interviews.services import respond
from core.errors import NotFound
from core.masking import mask_email
from core.ratelimit import client_ip
from core.views import PublicAPIView


def _resolve(request, token: str):
    application = application_for_status_token(token)
    if application is None:
        raise NotFound("We could not find that status link.")
    candidate = application.candidate
    access.require_trusted_device(
        request, candidate.email_hash, masked_email=mask_email(candidate.email)
    )
    return application


def _interview(application, interview_id) -> Interview:
    found = (
        Interview.objects.filter(pk=interview_id, application=application)
        .exclude(state="completed")
        .first()
    )
    if found is None:
        raise NotFound("We could not find that interview.")
    return found


def public_interviews_payload(application) -> dict:
    """The refreshed ``interviews`` section (what the status page re-renders)."""
    return selectors.public_interviews_section(application) or {"items": []}


class InterviewIcsView(ProblemExtrasMixin, PublicAPIView):
    """``GET .../interviews/<id>/ics``: the same event the invitation carried (REQUEST, or CANCEL
    when the interview is cancelled or postponed)."""

    def get(self, request, token, id):
        from core.messaging.ics import build_ics

        application = _resolve(request, token)
        interview = _interview(application, id)
        cancelled = interview.state in ("cancelled", "postponed")
        event = emails.ics_event(interview, application, cancelled=cancelled)
        body = build_ics(event, organizer_email=emails.organizer_email(application, interview))
        response = HttpResponse(body, content_type="text/calendar; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="interview.ics"'
        response["Cache-Control"] = "no-store"
        return response


class ConfirmView(ProblemExtrasMixin, PublicAPIView):
    # The idempotency store keeps the request path, which holds the raw status token (AS-206).
    # Repeats are safe anyway: the same answer is a service no-op, and the route is rate limited.
    idempotent = False

    def post(self, request, token, id):
        application = _resolve(request, token)
        access.require_company_active_for_write(application)
        _interview(application, id)
        respond.candidate_respond(
            application, id, response="confirmed", ip=client_ip(request), request=request
        )
        return Response(public_interviews_payload(application))


class DeclineView(ProblemExtrasMixin, PublicAPIView):
    idempotent = False  # see ConfirmView

    def post(self, request, token, id):
        application = _resolve(request, token)
        access.require_company_active_for_write(application)
        _interview(application, id)
        data = DeclineInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        respond.candidate_respond(
            application,
            id,
            response="declined",
            reason=data.validated_data["reason"],
            ip=client_ip(request),
            request=request,
        )
        return Response(public_interviews_payload(application))
