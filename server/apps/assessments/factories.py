"""Factories for assessments. ``make_document`` stores a tiny real PDF through core.storage."""

from __future__ import annotations

from decimal import Decimal

import factory
from factory.django import DjangoModelFactory

from apps.applications.factories import ApplicationFactory
from apps.assessments.models import Assessment, AssessmentFile, AssessmentResult
from apps.jobs.factories import JobPostFactory
from apps.requisitions.factories import UserFactory
from core.models import Document, DocumentBlob

_PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def make_document(company=None, *, owner_type="test.file", name="file.pdf", data: bytes = _PDF):
    """A Document row (with its blob) for FKs; bypasses upload checks on purpose."""
    import hashlib

    digest = hashlib.sha256(data).hexdigest()
    DocumentBlob.objects.get_or_create(
        sha256=digest, defaults={"data": data, "size_bytes": len(data)}
    )
    return Document.objects.create(
        company=company,
        owner_type=owner_type,
        original_filename=name,
        content_type="application/pdf",
        size_bytes=len(data),
        sha256_id=digest,
    )


class AssessmentFactory(DjangoModelFactory):
    class Meta:
        model = Assessment

    job_post = factory.SubFactory(JobPostFactory)
    version_no = 1
    max_marks = Decimal("50.0")
    pass_marks = Decimal("20.0")
    instructions = "Answer all questions."


class AssessmentFileFactory(DjangoModelFactory):
    class Meta:
        model = AssessmentFile

    assessment = factory.SubFactory(AssessmentFactory)
    label = "Set A"
    kind = "paper"
    document = factory.LazyAttribute(lambda o: make_document(o.assessment.job_post.company))


class AssessmentResultFactory(DjangoModelFactory):
    class Meta:
        model = AssessmentResult

    application = factory.SubFactory(ApplicationFactory)
    assessment = factory.SubFactory(
        AssessmentFactory, job_post=factory.SelfAttribute("..application.job_post")
    )
    attended = True
    marks = Decimal("32.5")
    set_label = "Set A"
    entered_by = factory.SubFactory(UserFactory)
