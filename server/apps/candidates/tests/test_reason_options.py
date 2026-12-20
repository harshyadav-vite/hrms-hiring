"""U54 C3 (SEC-V16-04): the candidate status payload carries ``reasonOptions``: active labels of the
candidate-facing reason lists only. Staff categories, switched-off options, ids and other companies'
options never reach a public page."""

from __future__ import annotations

import json

import pytest

from apps.applications.factories import ApplicationFactory
from apps.candidates.factories import CandidateFactory
from apps.candidates.tests.apply_env import EMAIL
from apps.candidates.tests.test_status import BASE, token_for, trusted
from apps.masters import selectors as masters
from apps.masters.models import CANDIDATE_REASON_CATEGORIES, REASON_CATEGORIES, ReasonOption
from core.models import Event
from core.normalize import email_hash
from core.testing.asserts import assert_no_internal_fields

pytestmark = pytest.mark.django_db

PUBLIC = ("offerDecline", "candidateWithdraw", "interviewCantAttend")


@pytest.fixture
def application(job):
    candidate = CandidateFactory(email=EMAIL, email_hash=email_hash(EMAIL), full_name="Ravi Kumar")
    return ApplicationFactory(job_post=job, candidate=candidate, stage="applied")


def option(company, category, label, position=0, status="active"):
    return ReasonOption.objects.create(
        company=company, category=category, label=label, position=position, status=status
    )


def status_body(application):
    resp = trusted(application).get(f"{BASE}/{token_for(application)}")
    assert resp.status_code == 200, resp.content
    return resp


def test_the_payload_lists_active_labels_of_the_candidate_categories_in_order(
    company, application
):
    option(company, "candidate_withdraw", "Found another job", 2)
    option(company, "candidate_withdraw", "Personal reasons", 1)
    option(company, "offer_decline", "Salary too low")
    option(company, "interview_cant_attend", "Unwell")
    body = status_body(application).json()
    assert set(body["reasonOptions"]) == set(PUBLIC)
    assert body["reasonOptions"]["candidateWithdraw"] == ["Personal reasons", "Found another job"]
    assert body["reasonOptions"]["offerDecline"] == ["Salary too low"]
    assert body["reasonOptions"]["interviewCantAttend"] == ["Unwell"]
    assert_no_internal_fields(body)


def test_every_staff_category_stays_out_of_the_payload(company, application):
    staff = [c for c, _ in REASON_CATEGORIES if c not in CANDIDATE_REASON_CATEGORIES]
    assert staff, "the test needs at least one staff category"
    for i, category in enumerate(staff):
        option(company, category, f"STAFF-ONLY-{i}-{category}")
    option(company, "candidate_withdraw", "Public one")
    resp = status_body(application)
    raw = resp.content.decode()
    assert "STAFF-ONLY" not in raw
    for category in staff:
        assert category not in raw  # not as a key, not as a value
    assert json.loads(raw)["reasonOptions"]["candidateWithdraw"] == ["Public one"]


def test_switched_off_options_and_ids_are_never_sent(company, application):
    row = option(company, "offer_decline", "Switched off", status="inactive")
    option(company, "offer_decline", "Still on")
    raw = status_body(application).content.decode()
    assert "Switched off" not in raw and str(row.pk) not in raw
    body = json.loads(raw)
    assert body["reasonOptions"]["offerDecline"] == ["Still on"]
    # labels only: plain strings, no objects
    assert all(
        isinstance(label, str) for labels in body["reasonOptions"].values() for label in labels
    )


def test_another_companys_options_are_not_shown(company, other_company, application):
    option(other_company, "candidate_withdraw", "Other company label")
    option(company, "candidate_withdraw", "Mine")
    raw = status_body(application).content.decode()
    assert "Other company label" not in raw
    assert json.loads(raw)["reasonOptions"]["candidateWithdraw"] == ["Mine"]


def test_no_lists_means_empty_lists_not_a_missing_key(application):
    body = status_body(application).json()
    assert body["reasonOptions"] == {key: [] for key in PUBLIC}


def test_the_selector_only_knows_the_candidate_categories(company):
    for category, _ in REASON_CATEGORIES:
        option(company, category, f"Label {category}")
    result = masters.public_reason_options(company)
    assert set(result) == set(CANDIDATE_REASON_CATEGORIES)
    assert sum(len(v) for v in result.values()) == len(CANDIDATE_REASON_CATEGORIES)


def test_reason_source_is_list_only_for_an_active_option_of_that_category(company, other_company):
    option(company, "candidate_withdraw", "Found another job")
    option(company, "candidate_withdraw", "Gone", status="inactive")
    option(other_company, "candidate_withdraw", "Foreign label")
    source = masters.reason_source
    assert source(company, "candidate_withdraw", "Found another job") == "list"
    assert source(company, "candidate_withdraw", "  found   ANOTHER job ") == "list"
    assert source(company, "candidate_withdraw", "Gone") == "other"
    assert source(company, "offer_decline", "Found another job") == "other"  # wrong category
    assert source(company, "candidate_withdraw", "Foreign label") == "other"  # other company
    assert source(company, "candidate_withdraw", "My own words") == "other"
    assert source(company, "candidate_withdraw", "") == "other"
    assert source(company, "candidate_withdraw", "x" * 5000) == "other"


def test_withdraw_records_reason_source_in_the_event(company, application):
    option(company, "candidate_withdraw", "Found another job")
    client = trusted(application)
    url = f"{BASE}/{token_for(application)}/withdraw"
    assert client.post(url, {"reason": "Found another job"}, format="json").status_code == 200
    event = Event.objects.filter(
        event_type="applications.application.stage_changed", subject_id=application.pk
    ).latest("occurred_at")
    assert event.payload["reason"] == "Found another job"
    assert event.payload["reason_source"] == "list"


def test_withdraw_with_own_words_is_other_and_an_empty_reason_has_no_source(
    company, application, job
):
    option(company, "candidate_withdraw", "Found another job")
    other = ApplicationFactory(
        job_post=job,
        candidate=CandidateFactory(
            email="b@example.test", email_hash=email_hash("b@example.test"), full_name="B"
        ),
        stage="applied",
    )
    resp = trusted(application).post(
        f"{BASE}/{token_for(application)}/withdraw", {"reason": "Moving abroad"}, format="json"
    )
    assert resp.status_code == 200
    resp = trusted(other).post(f"{BASE}/{token_for(other)}/withdraw", {}, format="json")
    assert resp.status_code == 200
    first = Event.objects.filter(
        event_type="applications.application.stage_changed", subject_id=application.pk
    ).latest("occurred_at")
    second = Event.objects.filter(
        event_type="applications.application.stage_changed", subject_id=other.pk
    ).latest("occurred_at")
    assert first.payload["reason_source"] == "other"
    assert "reason_source" not in second.payload


def test_a_withdraw_reason_over_500_characters_is_a_400_not_a_cut(application):
    resp = trusted(application).post(
        f"{BASE}/{token_for(application)}/withdraw", {"reason": "x" * 501}, format="json"
    )
    assert resp.status_code == 400
    application.refresh_from_db()
    assert application.stage == "applied"
