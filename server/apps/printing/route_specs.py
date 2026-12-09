"""Route specs for the printing API (U18 sweeps).

All three routes need ``applications.print``, a panel-also key: a panel member holds it on their own
job, so they are declared ``member`` and the object-level lookup decides (404 outside the caller's
scope, 403 on a visible row without the key; covered in ``apps/printing/tests``).
"""

from __future__ import annotations

import io

from pypdf import PdfWriter

from apps.applications.factories import ApplicationFactory
from apps.applications.models import Answer
from apps.assessments.factories import make_document
from apps.assessments.route_specs import application_kwargs, batch_kwargs
from apps.interviews.factories import InterviewBatchFactory, InterviewFactory
from apps.interviews.models import InterviewBatch
from apps.jobs.factories import JobPostFactory
from tests.integration.route_spec import RouteSpec


def resume_batch_kwargs(company) -> dict:
    """A day with one candidate whose resume is a stored one-page PDF, so the merged file can be
    built (an empty day is a 409 by design)."""
    found = (
        InterviewBatch.objects.filter(
            job_post__company=company, interviews__application__answers__question_id="qresume"
        )
        .order_by("created_at")
        .first()
    )
    if found is None:
        batch = InterviewBatchFactory(job_post=JobPostFactory(company=company, state="published"))
        app = ApplicationFactory(job_post=batch.job_post, stage="interview")
        InterviewFactory(application=app, batch=batch)
        writer = PdfWriter()
        writer.add_blank_page(width=200, height=200)
        out = io.BytesIO()
        writer.write(out)
        doc = make_document(company, owner_type="application.resume", data=out.getvalue())
        doc.owner_id = app.pk
        doc.save()
        row = Answer(application=app, question_id="qresume")
        row.set_value([{"documentId": str(doc.pk), "filename": "cv.pdf"}], sensitive=False)
        row.save()
        found = batch
    return {"id": str(found.pk)}


ROUTE_SPECS: list[RouteSpec] = [
    RouteSpec(
        "printing:application-sheet",
        ("GET",),
        access="member",
        url_kwargs=application_kwargs,
        object_scoped=True,
    ),
    RouteSpec(
        "printing:batch-sheets",
        ("GET",),
        access="member",
        url_kwargs=batch_kwargs,
        object_scoped=True,
    ),
    RouteSpec(
        "printing:batch-resumes",
        ("GET",),
        access="member",
        url_kwargs=resume_batch_kwargs,
        object_scoped=True,
    ),
]
