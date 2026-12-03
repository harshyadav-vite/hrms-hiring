"""Route specs for the public candidate endpoints: OTP and careers (no sign-in by design)."""

from __future__ import annotations

from apps.forms.factories import ensure_form_version
from apps.jobs.factories import JobPostFactory
from apps.jobs.models import JobPost
from tests.integration.route_spec import RouteSpec

SLUG = "route-spec-job"


def company_slug(company) -> dict:
    return {"company": company.slug}


def job_slug(company) -> dict:
    """A published public job of the company (find or create)."""
    job = JobPost.objects.filter(company=company, slug=SLUG).first()
    if job is None:
        job = JobPostFactory(company=company, state="published", slug=SLUG, title="Route spec job")
        ensure_form_version(job)
    return {"company": company.slug, "slug": job.slug}


def job_id_kwargs(company) -> dict:
    job_slug(company)
    return {"job_id": JobPost.objects.get(company=company, slug=SLUG).pk}


ROUTE_SPECS: list[RouteSpec] = [
    RouteSpec(
        "candidates:otp-send", ("POST",), access="public", note="rate limited, no idempotency"
    ),
    RouteSpec("candidates:otp-verify", ("POST",), access="public"),
    RouteSpec("candidates:public-company", ("GET",), access="public", url_kwargs=company_slug),
    RouteSpec("candidates:public-jobs", ("GET",), access="public", url_kwargs=company_slug),
    RouteSpec("candidates:public-job", ("GET",), access="public", url_kwargs=job_slug),
    RouteSpec(
        "candidates:apply-upload",
        ("POST",),
        access="signed_out",
        url_kwargs=job_id_kwargs,
        note="apply token (X-Apply-Token); a missing token answers 400 APPLY_TOKEN_INVALID",
    ),
    RouteSpec(
        "candidates:apply-submit",
        ("POST",),
        access="signed_out",
        url_kwargs=job_id_kwargs,
        note="apply token (X-Apply-Token); a missing token answers 400 APPLY_TOKEN_INVALID",
    ),
]
