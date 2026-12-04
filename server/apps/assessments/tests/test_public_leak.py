"""The test set never appears in a public endpoint, email or status page (CONTRACTS section 6,
plan "Security: test set secrecy", brief U14)."""

from __future__ import annotations

import json
import re
from importlib import import_module
from pathlib import Path

import pytest
from django.conf import settings
from django.urls import URLPattern, URLResolver

from apps.applications.factories import ApplicationFactory
from apps.assessments.factories import (
    AssessmentFactory,
    AssessmentFileFactory,
    AssessmentResultFactory,
)
from core import registries
from core.testing.asserts import assert_no_internal_fields

pytestmark = pytest.mark.django_db

SERVER = Path(settings.BASE_DIR) if hasattr(settings, "BASE_DIR") else Path(__file__).parents[3]
FORBIDDEN_ROUTE_WORDS = (
    "assessment",
    "offer-template",
    "offer_template",
    "test-set",
    "answer",
    "print-sheet",
    "resumes.pdf",
)


def _walk(patterns, prefix=""):
    for item in patterns:
        if isinstance(item, URLResolver):
            yield from _walk(item.url_patterns, prefix + str(item.pattern))
        elif isinstance(item, URLPattern):
            yield prefix + str(item.pattern), item.name or ""


def public_routes() -> list[tuple[str, str]]:
    routes = []
    for name in settings.HRMS_APPS:
        module = import_module(f"apps.{name}.urls")
        routes += list(_walk(getattr(module, "public_urlpatterns", [])))
    return routes


def test_no_public_route_mentions_the_test_set_or_offer_templates():
    routes = public_routes()
    assert routes, "expected at least the public routes of the other apps (or none yet)"
    for pattern, name in routes:
        text = f"{pattern} {name}".lower()
        assert not any(word in text for word in FORBIDDEN_ROUTE_WORDS), (pattern, name)


def test_public_urlpatterns_of_the_two_apps_are_empty():
    # offers gain a public route for the candidate's own letter in U27 (letters, never templates);
    # assessments never get one.
    assessments = import_module("apps.assessments.urls")
    assert assessments.public_urlpatterns == []
    for pattern, name in _walk(import_module("apps.offers.urls").public_urlpatterns):
        assert "template" not in f"{pattern} {name}".lower()


def test_staff_test_set_urls_are_not_under_public(anon_api, company):
    from apps.jobs.factories import JobPostFactory

    job = JobPostFactory(company=company, state="published")
    for path in (
        f"/api/v1/public/jobs/{job.pk}/assessment",
        f"/api/v1/public/companies/{company.slug}/jobs/{job.slug}/assessment",
        f"/api/v1/public/assessment/{job.pk}",
    ):
        assert anon_api.get(path).status_code == 404
    staff = f"/api/v1/c/{company.slug}/jobs/{job.pk}/assessment"
    assert anon_api.get(staff).status_code == 401


def test_public_modules_never_import_assessments_or_offer_templates():
    offenders = []
    for path in (SERVER / "apps").glob("*/public*.py"):
        text = path.read_text(encoding="utf-8")
        if re.search(r"apps\.assessments|\bAssessment\w*\b|OfferTemplate|offer_template", text):
            offenders.append(str(path.relative_to(SERVER)))
    assert not offenders, offenders


def test_email_templates_carry_no_test_set_wording():
    pattern = re.compile(
        r"answer key|test set|question paper|assessment|max(imum)? marks|pass(ing)? marks?",
        re.IGNORECASE,
    )
    files = sorted((SERVER / "templates" / "email").glob("*"))
    assert files
    hits = [f.name for f in files if pattern.search(f.read_text(encoding="utf-8"))]
    assert not hits, hits


def test_status_sections_and_public_payloads_carry_no_test_set_data(company):
    """Build a candidate with a full test set and a score, then run every registered status
    section: nothing about the test set may come out."""
    app = ApplicationFactory(job_post__company=company, stage="interview")
    assessment = AssessmentFactory(
        job_post=app.job_post, instructions="SECRET-INSTRUCTIONS bring a calculator"
    )
    AssessmentFileFactory(assessment=assessment, label="SECRET-SET-A")
    AssessmentFileFactory(assessment=assessment, kind="answer_key", label="SECRET-KEY")
    AssessmentResultFactory(application=app, assessment=assessment, marks=42.5)
    for section_id, fn in registries.status_sections.ordered():
        payload = fn(app)
        if payload is None:
            continue
        assert_no_internal_fields(payload)
        blob = json.dumps(payload, default=str)
        for secret in ("SECRET-", "42.5", "calculator"):
            assert secret not in blob, (section_id, secret)


def test_public_serializer_modules_list_no_assessment_fields():
    """Static guard: the keys the public payload builders use never name test-set fields."""
    banned = re.compile(r"['\"](maxMarks|passMarks|answerKey|testSet|papers?)['\"]")
    hits = []
    for path in (SERVER / "apps").glob("*/public*.py"):
        if banned.search(path.read_text(encoding="utf-8")):
            hits.append(path.name)
    assert not hits, hits
