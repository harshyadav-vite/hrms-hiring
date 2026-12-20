"""Offer letter API, staff only (U27).

POST applications/<id>/offer-letter/preview   offers.release  {designation, joiningDate, acceptBy?,
                                              senderId?, signatoryId?, signatoryName?,
                                              signatoryTitle?}
POST applications/<id>/offer-letter/release   offers.release  {previewId}
GET  applications/<id>/offer-letters          offers.view     the chain and what the manager may do
POST offer-letters/<id>/revise                offers.release  {reason, previewId, designation?, ...}
POST offer-letters/<id>/withdraw              offers.release  {reason}
GET  applications/<id>/hiring-record.pdf      hiring_record.view (HR admin, technical admin)

A job or application outside the caller's scope is a 404 (the key is checked first: 403). The hiring
record is the only place the negotiated salary appears in a document, so its key is held by the
HR admin alone: the hiring manager gets 403 here.
"""

from __future__ import annotations

from rest_framework import serializers
from rest_framework.response import Response

from apps.applications.scoping import get_application_for
from apps.offers import hiring_record, letters, selectors
from apps.offers.models import OfferLetter
from core import storage
from core.errors import NotFound
from core.permissions.drf import require_permission
from core.views import CompanyAPIView


def _perm(key: str):
    return [*CompanyAPIView.permission_classes, require_permission(key)]


class _Text(serializers.CharField):
    """Accepts blanks and long text so the service gives the friendly field error."""

    def __init__(self, **kwargs):
        kwargs.setdefault("allow_blank", True)
        kwargs.setdefault("trim_whitespace", False)
        kwargs.setdefault("max_length", 2000)
        super().__init__(**kwargs)


class PreviewInputSerializer(serializers.Serializer):
    designation = _Text(required=False)
    joining_date = serializers.DateField(required=False, allow_null=True)
    accept_by = serializers.DateField(required=False, allow_null=True)
    sender_id = _Text(required=False, allow_null=True, max_length=64)
    signatory_id = _Text(required=False, allow_null=True, max_length=64)
    signatory_name = _Text(required=False)
    signatory_title = _Text(required=False)


class ReleaseInputSerializer(serializers.Serializer):
    preview_id = _Text(max_length=64)


class ReviseInputSerializer(serializers.Serializer):
    reason = _Text(required=False)
    preview_id = _Text(max_length=64)
    designation = _Text(required=False)
    joining_date = serializers.DateField(required=False, allow_null=True)
    accept_by = serializers.DateField(required=False, allow_null=True)


class WithdrawInputSerializer(serializers.Serializer):
    reason = _Text(required=False)


def preview_payload(preview, warnings: list[str]) -> dict:
    return {
        "preview_id": str(preview.pk),
        "document_id": str(preview.pdf_id),
        "file_name": preview.pdf.original_filename,
        "template_name": preview.template.name,
        "template_version": preview.template.version,
        "offer_date": preview.inputs.get("offer_date"),
        "warnings": warnings,
    }


class PreviewView(CompanyAPIView):
    permission_classes = _perm("offers.release")
    # The service converts with LibreOffice under the system-wide advisory lock and stores the
    # result in its own short transaction: no request transaction is held during the wait.
    atomic_writes = False

    def post(self, request, company, id):
        body = PreviewInputSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        preview, warnings = letters.preview_letter(
            ctx=request.ctx, application_id=id, raw=dict(body.validated_data), request=request
        )
        return Response(preview_payload(preview, warnings), status=201)


class ReleaseView(CompanyAPIView):
    permission_classes = _perm("offers.release")

    def post(self, request, company, id):
        body = ReleaseInputSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        letter, warnings = letters.release_letter(
            ctx=request.ctx,
            application_id=id,
            preview_id=body.validated_data["preview_id"],
            request=request,
        )
        return Response(
            {"letter": selectors.letter_payload(letter), "warnings": warnings}, status=201
        )


class LettersView(CompanyAPIView):
    permission_classes = _perm("offers.view")

    def get(self, request, company, id):
        application = get_application_for(request.ctx, id, need="offers.view")
        ctx = request.ctx
        today = selectors._today_ist()
        rows = [
            selectors.letter_payload(x, today=today) for x in selectors.letters_for(application.pk)
        ]
        can_release = ctx.has("offers.release")
        eligible, reason, code, mode = False, None, None, None
        if can_release:
            try:
                mode = letters.mode_for(application)
                letters.effective_template(application)
                eligible = True
            except Exception as exc:  # noqa: BLE001 - a refusal is the answer, not an error
                reason = getattr(exc, "detail", None) or "An offer cannot be released now."
                code = getattr(exc, "code", None)
        template = None
        if application.job_post_id:
            current = selectors.job_offer_template(application.job_post)
            if current is not None:
                template = {
                    "name": current.name,
                    "version": current.version,
                    "is_draft_seed": current.is_draft_seed,
                }
        record = None
        if ctx.has("hiring_record.view"):
            record = hiring_record.availability(application)
        return Response(
            {
                "letters": rows,
                "can_release": can_release,
                "release": {"eligible": eligible, "reason": reason, "code": code},
                "mode": mode,
                "template": template,
                "hiring_record": record,
            }
        )


class ReviseView(CompanyAPIView):
    permission_classes = _perm("offers.release")

    def post(self, request, company, id):
        body = ReviseInputSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = body.validated_data
        letter, warnings = letters.revise_letter(
            ctx=request.ctx,
            letter_id=id,
            reason=data.get("reason"),
            preview_id=data["preview_id"],
            overrides={
                "designation": data.get("designation"),
                "joining_date": data.get("joining_date"),
                "accept_by": data.get("accept_by"),
            },
            request=request,
        )
        return Response(
            {"letter": selectors.letter_payload(letter), "warnings": warnings}, status=201
        )


class WithdrawView(CompanyAPIView):
    permission_classes = _perm("offers.release")

    def post(self, request, company, id):
        body = WithdrawInputSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        letter = letters.withdraw_letter(
            ctx=request.ctx, letter_id=id, reason=body.validated_data.get("reason"), request=request
        )
        return Response({"letter": selectors.letter_payload(OfferLetter.objects.get(pk=letter.pk))})


class HiringRecordView(CompanyAPIView):
    """The hiring record PDF, streamed through the audited core response."""

    permission_classes = _perm("hiring_record.view")

    def get(self, request, company, id):
        application = get_application_for(request.ctx, id, need="hiring_record.view")
        record = hiring_record.record_for(application)
        if record is None:
            raise NotFound("The hiring record has not been made yet.")
        return storage.file_response(
            record.pdf,
            disposition="inline",
            request=request,
            ctx=request.ctx,
            event_type="offers.hiring_record.viewed",
        )
