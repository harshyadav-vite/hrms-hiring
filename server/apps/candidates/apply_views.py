"""Public apply endpoints (U20): file uploads and submit. Both need the apply token (header
``X-Apply-Token``: this verified email, for this job) and answer ``Cache-Control: no-store``.
Writes are idempotent (header) and rate limited per IP and per verified email.

The apply response carries **no status link**: the 24-hour idempotency store keeps response bodies,
and a link is a secret. It goes by email and the browser is already trusted from the OTP step.
"""

from __future__ import annotations

from rest_framework.response import Response

from apps.candidates import access, selectors
from apps.candidates.access import ProblemExtrasMixin
from apps.candidates.serializers import ApplyInputSerializer
from apps.candidates.services import apply as apply_service
from apps.candidates.services import uploads
from apps.forms.selectors import published_version
from core.errors import NotFound
from core.ratelimit import check_or_raise, client_ip
from core.views import PublicAPIView

HOUR = 3600
APPLY_PER_IP_PER_HOUR = 20
APPLY_PER_EMAIL_PER_HOUR = 10
UPLOAD_PER_IP_PER_HOUR = 60
UPLOAD_PER_EMAIL_PER_HOUR = 40
APPLY_BODY_LIMIT = 512 * 1024


def _limit(prefix: str, ip: str | None, email_hash: str, per_ip: int, per_email: int) -> None:
    check_or_raise(f"{prefix}:ip:{ip or 'unknown'}", limit=per_ip, window_seconds=HOUR)
    check_or_raise(f"{prefix}:email:{email_hash}", limit=per_email, window_seconds=HOUR)


class _ApplyBase(ProblemExtrasMixin, PublicAPIView):
    body_limit = APPLY_BODY_LIMIT

    def initial(self, request, *args, **kwargs):
        if request.method == "POST":
            access.require_body_size(request, self.body_limit)  # before the body is read
        super().initial(request, *args, **kwargs)


class UploadView(_ApplyBase):
    """``POST /api/v1/public/jobs/<id>/uploads``: multipart ``file`` + ``questionId``."""

    body_limit = uploads.UPLOAD_BODY_LIMIT

    def post(self, request, job_id):
        email_hash, _ = access.apply_token_from_request(request, job_id=job_id)
        job = selectors.reachable_job_by_id(job_id)
        if job is None:
            raise NotFound("We could not find that job.")
        _limit(
            "upload",
            client_ip(request),
            email_hash,
            UPLOAD_PER_IP_PER_HOUR,
            UPLOAD_PER_EMAIL_PER_HOUR,
        )
        version = published_version(job) if selectors.job_accepting(job) else None
        if version is None:
            raise access.JobNotAccepting()
        document = uploads.store_upload(
            job=job,
            schema=version.schema,
            question_id=str(
                request.data.get("question_id") or request.data.get("questionId") or ""
            ),
            uploaded_file=request.FILES.get("file"),
            email_hash=email_hash,
            request=request,
        )
        return Response(
            {
                "upload_id": str(document.pk),
                "filename": document.original_filename,
                "size_bytes": document.size_bytes,
            },
            status=201,
        )


class ApplyView(_ApplyBase):
    """``POST /api/v1/public/jobs/<id>/apply``."""

    def post(self, request, job_id):
        email_hash, _ = access.apply_token_from_request(request, job_id=job_id)
        ip = client_ip(request)
        _limit("apply", ip, email_hash, APPLY_PER_IP_PER_HOUR, APPLY_PER_EMAIL_PER_HOUR)
        data = ApplyInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data
        result = apply_service.submit_application(
            job_id=job_id,
            email_hash=email_hash,
            form_token=values["form_token"],
            answers=values["answers"],
            website=values["website"],
            whatsapp_opt_in=values["whatsapp_opt_in"],
            ip=ip,
            request=request,
        )
        return Response(
            {"number": result.number, "confirmation_message": result.confirmation_message},
            status=201,
        )
