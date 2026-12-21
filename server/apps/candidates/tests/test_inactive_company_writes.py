"""U61 C1 (Decision 7, AS-265): a deactivated company's status page stays readable, but every
candidate-side write on the application (withdraw, offer reply, document upload or submit,
interview reply) is refused with 409 ``COMPANY_INACTIVE`` and changes nothing."""

from __future__ import annotations

import uuid

import pytest

from apps.applications.factories import ApplicationFactory
from apps.applications.models import Application
from apps.candidates.factories import CandidateFactory
from apps.candidates.tests.apply_env import EMAIL
from apps.candidates.tests.test_status import token_for, trusted
from core.normalize import email_hash
from core.testing.asserts import assert_problem

pytestmark = pytest.mark.django_db
BASE = "/api/v1/public/applications"


@pytest.fixture
def application(job):
    candidate = CandidateFactory(email=EMAIL, email_hash=email_hash(EMAIL), full_name="Ravi Kumar")
    return ApplicationFactory(job_post=job, candidate=candidate, stage="applied")


def write_calls(token: str) -> list[tuple[str, dict]]:
    item, interview = "item-1", uuid.uuid4()
    return [
        (f"{BASE}/{token}/withdraw", {"reason": "changed my mind"}),
        (f"{BASE}/{token}/offer/accept", {"accept": True, "fullName": "Ravi Kumar"}),
        (f"{BASE}/{token}/offer/decline", {"reason": "no"}),
        (f"{BASE}/{token}/documents/uploads", {}),
        (f"{BASE}/{token}/documents/items/{item}/value", {"value": "x"}),
        (f"{BASE}/{token}/documents/items/{item}/remove-file", {"documentId": "d1"}),
        (f"{BASE}/{token}/documents/submit", {}),
        (f"{BASE}/{token}/interviews/{interview}/confirm", {}),
        (f"{BASE}/{token}/interviews/{interview}/decline", {"reason": "away"}),
    ]


def test_every_candidate_write_is_refused_for_an_inactive_company(application, company):
    company.status = "inactive"
    company.save(update_fields=["status"])
    token = token_for(application)
    client = trusted(application)
    for url, body in write_calls(token):
        resp = client.post(url, body, format="json")
        assert_problem(resp, 409, "COMPANY_INACTIVE")
    application.refresh_from_db()
    assert application.stage == "applied" and application.is_open


def test_the_status_page_stays_readable_for_an_inactive_company(application, company):
    company.status = "inactive"
    company.save(update_fields=["status"])
    resp = trusted(application).get(f"{BASE}/{token_for(application)}")
    assert resp.status_code == 200


def test_an_untrusted_browser_learns_nothing_about_the_company(application, company):
    from core.testing.clients import anonymous_client

    company.status = "inactive"
    company.save(update_fields=["status"])
    resp = anonymous_client().post(
        f"{BASE}/{token_for(application)}/withdraw", {"reason": ""}, format="json"
    )
    assert_problem(resp, 401, "OTP_REQUIRED")


def test_withdraw_still_works_for_an_active_company(application):
    resp = trusted(application).post(
        f"{BASE}/{token_for(application)}/withdraw", {"reason": ""}, format="json"
    )
    assert resp.status_code == 200
    assert Application.objects.get(pk=application.pk).stage == "withdrawn"


def test_reactivating_the_company_lifts_the_refusal(application, company):
    company.status = "inactive"
    company.save(update_fields=["status"])
    client, token = trusted(application), token_for(application)
    assert_problem(
        client.post(f"{BASE}/{token}/withdraw", {}, format="json"), 409, "COMPANY_INACTIVE"
    )
    company.status = "active"
    company.save(update_fields=["status"])
    assert client.post(f"{BASE}/{token}/withdraw", {}, format="json").status_code == 200


def test_the_status_payload_does_not_offer_withdraw_for_an_inactive_company(application, company):
    client, token = trusted(application), token_for(application)
    assert client.get(f"{BASE}/{token}").json()["application"]["canWithdraw"] is True
    company.status = "inactive"
    company.save(update_fields=["status"])
    assert client.get(f"{BASE}/{token}").json()["application"]["canWithdraw"] is False
