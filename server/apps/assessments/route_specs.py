"""Route specs for the test-set API (U18 sweeps).

The test set is staff only. Every write needs ``assessments.manage`` (HR admin and hiring manager;
recruiters and panel members get 403 from the permission class before any job is looked up), so the
sweep proves the recruiter and panel limits on upload, replace and remove of papers and the answer
key. ``GET jobs/<id>/assessment`` is panel-capable (``assessments.view`` is a panel key too): a
person on the job's panel reads it without the role key, so it is declared ``member`` and the
object-level rule (404 off the job, answer key absent unless ``assessments.answer_key.view``) is
covered by ``apps/assessments/tests/test_testset_api.py``. The answer key's file itself is served by
the core document routes (``core/route_specs.py``), whose provider is tested there too.
"""

from __future__ import annotations

import uuid

from apps.jobs.factories import JobPostFactory
from tests.integration.route_spec import RouteSpec


def job_kwargs(company) -> dict:
    return {"job_id": str(JobPostFactory(company=company, state="draft").pk)}


def file_kwargs(company) -> dict:
    return {**job_kwargs(company), "file_id": str(uuid.uuid4())}


MANAGE = "assessments.manage"

ROUTE_SPECS: list[RouteSpec] = [
    RouteSpec(
        "assessments:assessment",
        ("GET",),
        access="member",
        url_kwargs=job_kwargs,
        note="panel members read it; the job-level check decides (404 off the job)",
    ),
    RouteSpec(
        "assessments:assessment",
        ("PUT",),
        access="permission",
        permission=MANAGE,
        url_kwargs=job_kwargs,
    ),
    RouteSpec(
        "assessments:assessment-files",
        ("POST",),
        access="permission",
        permission=MANAGE,
        url_kwargs=job_kwargs,
        note="papers and the answer key (the key also needs assessments.answer_key.view)",
    ),
    RouteSpec(
        "assessments:assessment-file",
        ("DELETE",),
        access="permission",
        permission=MANAGE,
        url_kwargs=file_kwargs,
    ),
]
