"""Test-set API, staff only (CONTRACTS section 3, UNITS U14).

GET    jobs/<id>/assessment                      the job's test set (answer key only if allowed)
PUT    jobs/<id>/assessment                      max / pass marks and instructions (new version
                                                 once scores exist)
POST   jobs/<id>/assessment/files                upload a paper or the answer key (multipart)
DELETE jobs/<id>/assessment/files/<file_id>      remove one

Access is decided per job with ``job_permissions``: a job outside the caller's scope is a 404 (also
for another company's job), a visible job without the key is a 403. Files are opened through the
core document endpoints, whose ``document_access`` provider is in ``registrations``.
"""

from __future__ import annotations

from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.assessments import selectors, services
from apps.jobs.scoping import get_job_for, job_permissions
from core.permissions.drf import require_permission
from core.views import CompanyAPIView

CanManage = require_permission("assessments.manage")


class _Marks(serializers.JSONField):
    """Any JSON scalar: the service gives the friendly one-decimal / range messages."""


class TestSetInputSerializer(serializers.Serializer):
    __test__ = False  # not a pytest class

    max_marks = _Marks(required=False, allow_null=True)
    pass_marks = _Marks(required=False, allow_null=True)
    instructions = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, trim_whitespace=False, max_length=20000
    )
    expected_updated_at = serializers.DateTimeField(required=False, allow_null=True)


class FileInputSerializer(serializers.Serializer):
    label = serializers.CharField(required=False, allow_blank=True, max_length=500)
    kind = serializers.ChoiceField(choices=["paper", "answer_key"], default="paper")


def _payload(job, ctx) -> dict:
    return selectors.job_assessment_payload(job, perms=job_permissions(ctx, job))


class JobAssessmentView(CompanyAPIView):
    def get_permissions(self):
        # GET is panel-capable: the job-level check (``get_job_for``) decides. Writes need the key.
        return [IsAuthenticated()] if self.request.method == "GET" else [CanManage()]

    def get(self, request, company, job_id):
        job = get_job_for(request.ctx, job_id, need="assessments.view")
        return Response(_payload(job, request.ctx))

    def put(self, request, company, job_id):
        job = get_job_for(request.ctx, job_id, need="assessments.manage")
        body = TestSetInputSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = dict(body.validated_data)
        expected = data.pop("expected_updated_at", None)
        _assessment, versioned = services.save_test_set(
            ctx=request.ctx, job=job, data=data, expected_updated_at=expected, request=request
        )
        payload = _payload(job, request.ctx)
        payload["versioned"] = versioned
        return Response(payload)


class JobAssessmentFilesView(CompanyAPIView):
    permission_classes = [CanManage]

    def post(self, request, company, job_id):
        job = get_job_for(request.ctx, job_id, need="assessments.manage")
        body = FileInputSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        _assessment, item, versioned = services.add_file(
            ctx=request.ctx,
            job=job,
            upload=request.FILES.get("file"),
            label=body.validated_data.get("label", ""),
            kind=body.validated_data["kind"],
            request=request,
        )
        payload = _payload(job, request.ctx)
        payload["versioned"] = versioned
        payload["fileId"] = str(item.pk)
        return Response(payload, status=201)


class JobAssessmentFileView(CompanyAPIView):
    permission_classes = [CanManage]

    def delete(self, request, company, job_id, file_id):
        job = get_job_for(request.ctx, job_id, need="assessments.manage")
        _assessment, versioned = services.remove_file(
            ctx=request.ctx, job=job, file_id=file_id, request=request
        )
        payload = _payload(job, request.ctx)
        payload["versioned"] = versioned
        return Response(payload)
