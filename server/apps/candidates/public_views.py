"""Public candidate endpoints (CONTRACTS 6): OTP, and (checkpoint 3) the careers API.

No authentication, never a company context. ``otp/send`` and ``otp/verify`` are exempt from the
idempotency header (CONTRACTS 4.9) and protected by their own limits (``services.otp``).
"""

from __future__ import annotations

from urllib.parse import urlsplit

from rest_framework.response import Response

from apps.candidates import access, selectors
from apps.candidates.access import ProblemExtrasMixin
from apps.candidates.kernel import application_for_status_token
from apps.candidates.serializers import OtpSendInputSerializer, OtpVerifyInputSerializer
from apps.candidates.services import otp
from core.auth import optional_staff_user
from core.errors import Forbidden, NotFound
from core.masking import mask_email
from core.middleware import origin_of, staff_origins
from core.normalize import email_hash
from core.ratelimit import client_ip
from core.tenancy import get_active_company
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


# --- careers API --------------------------------------------------------------------------------


_DEFAULT_PORTS = {"https": 443, "http": 80}


def normalise_origin(url: str) -> str:
    """``scheme://host[:port]`` in lower case with a default port dropped (``https://x.in:443`` is
    ``https://x.in``); ``""`` for anything that is not an origin. Both sides of a comparison go
    through this, so how an origin was typed or stored does not matter."""
    base = origin_of(url)
    if not base:
        return ""
    parts = urlsplit(base)
    try:
        port = parts.port
    except ValueError:
        return ""
    host = parts.hostname or ""
    if not host:
        return ""
    if ":" in host:
        host = f"[{host}]"
    if port is None or port == _DEFAULT_PORTS.get(parts.scheme):
        return f"{parts.scheme}://{host}"
    return f"{parts.scheme}://{host}:{port}"


def _enforce_company_origin(request, company) -> None:
    """The per-company CORS allow-list (C09).

    The CORS middleware answers with the union of every company's origins; here a browser request
    from an origin that this company has not allowed (and is not the app's own) is refused, so one
    company's site cannot read another company's jobs. Requests without an ``Origin`` header
    (servers, curl, same-origin page loads) are not browsers crossing sites and pass.
    """
    header = request.headers.get("Origin")
    if header is None:
        return
    origin = normalise_origin(header)
    allowed = {
        o for o in map(normalise_origin, [*(company.allowed_origins or []), *staff_origins()]) if o
    }
    if not origin or origin not in allowed:
        raise Forbidden(
            "This website is not allowed to show these jobs.", code="ORIGIN_NOT_ALLOWED"
        )


class _CompanyPublicView(ProblemExtrasMixin, PublicAPIView):
    def company_for(self, request, slug: str):
        company = get_active_company(slug)  # unknown or inactive: 404
        _enforce_company_origin(request, company)
        return company


class PublicCompanyView(_CompanyPublicView):
    """``GET /api/v1/public/companies/<company>``: name, slug and branding for a careers header."""

    def get(self, request, company):
        return Response(selectors.public_company_payload(self.company_for(request, company)))


class PublicJobListView(_CompanyPublicView):
    """``GET /api/v1/public/companies/<company>/jobs`` with ``search``, ``department``,
    ``location`` and ``employmentType``.

    Published jobs of visibility ``public``; ``link_only`` is never listed; ``internal`` is listed
    only when the request carries a valid staff bearer token of this company (F05).
    """

    def get(self, request, company):
        co = self.company_for(request, company)
        internal = selectors.staff_sees_internal(optional_staff_user(request), co)
        self.headers["Vary"] = "Origin, Authorization"
        return Response(
            selectors.list_public_jobs(co, request.query_params, include_internal=internal)
        )


class PublicJobDetailView(_CompanyPublicView):
    """``GET /api/v1/public/companies/<company>/jobs/<slug>``: reachable by link whatever the
    visibility; paused or closed posts answer with ``acceptingApplications: false`` (F07)."""

    def get(self, request, company, slug):
        co = self.company_for(request, company)
        job = selectors.reachable_job_by_slug(co, slug)
        if job is None:
            raise NotFound("We could not find that job.")
        return Response(selectors.public_job_payload(job))
