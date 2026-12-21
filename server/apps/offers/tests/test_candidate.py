"""The candidate's offer: status section, letter, accept, decline (U27 C3)."""

from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import pytest
from django.utils import timezone

from apps.applications.kernel import rotate_status_token
from apps.applications.models import Application, StageMove
from apps.candidates import access
from apps.candidates.public_status import public_status_payload
from apps.notifications.models import Notification
from apps.offers import candidate_service
from apps.offers.models import OfferLetter
from apps.offers.tasks import generate_hiring_record
from core.models import Event
from core.testing.asserts import assert_event, assert_no_internal_fields, assert_problem

pytestmark = pytest.mark.django_db


@pytest.fixture
def o(company, full_pipeline, anon_api):
    """An application at Offer with a released letter; ``o.client`` is the candidate's trusted
    browser, ``o.base`` the public path of the status link."""
    p = full_pipeline("offer", company=company)
    letter = p.offer_letter  # released, accept-by in a week
    token = rotate_status_token(p.application)
    anon_api.cookies[access.DEVICE_COOKIE] = access.issue_device(p.candidate.email_hash)
    return SimpleNamespace(
        p=p,
        app=p.application,
        letter=OfferLetter.objects.get(pk=letter.pk),
        client=anon_api,
        token=token,
        base=f"/api/v1/public/applications/{token}",
        name=p.candidate.full_name,
        hm=p.hiring_manager,
    )


def accept(o, name=None, **body):
    payload = {"accept": True, "fullName": name if name is not None else o.name, **body}
    return o.client.post(f"{o.base}/offer/accept", payload, format="json")


def decline(o, reason=None):
    body = {} if reason is None else {"reason": reason}
    return o.client.post(f"{o.base}/offer/decline", body, format="json")


# --- the section and the letter --------------------------------------------------------------------


def test_the_section_payload_has_no_staff_or_salary_fields(o):
    resp = o.client.get(f"{o.base}/offer")
    assert resp.status_code == 200
    body = resp.json()
    assert body == {
        "state": "released",
        "referenceNo": o.letter.reference_no,
        "designation": "Audit Associate",
        "joiningDate": o.letter.joining_date.isoformat(),
        "acceptBy": o.letter.accept_by.isoformat(),
        "overdue": False,
        "documentPath": "offer/pdf",
        "canRespond": True,
    }
    assert_no_internal_fields(body)
    status = o.client.get(o.base).json()
    assert status["sections"]["offer"] == body
    assert_no_internal_fields(status)
    assert o.hm.full_name not in str(status)


def test_the_section_is_registered_with_an_allowlist():
    from core import registries

    assert registries.status_sections.fields_of("offer") == frozenset(
        {
            "state",
            "reference_no",
            "designation",
            "joining_date",
            "accept_by",
            "overdue",
            "document_path",
            "can_respond",
        }
    )


def test_no_section_before_a_letter_exists(company, full_pipeline):
    p = full_pipeline("documents", company=company)
    assert "offer" not in public_status_payload(p.application)["sections"]


def test_overdue_is_never_shown_to_the_candidate_and_they_can_still_respond(o):
    from apps.offers.factories import OfferLetterFactory

    OfferLetter.objects.filter(pk=o.letter.pk).update(state="superseded")
    OfferLetterFactory(
        application=o.app,
        template=o.letter.template,
        reference_no="VDTC/HR/OL/2026-27/0099",
        accept_by=dt.date.today() - dt.timedelta(days=5),
        released_by=o.hm,
    )
    body = o.client.get(f"{o.base}/offer").json()
    assert body["overdue"] is False and body["canRespond"] is True
    assert accept(o).status_code == 200  # I05: accept-by passed is a staff flag only


def test_the_letter_streams_inline_and_is_logged(o):
    resp = o.client.get(f"{o.base}/offer/pdf")
    assert resp.status_code == 200 and resp["Content-Type"] == "application/pdf"
    assert "inline" in resp["Content-Disposition"] and resp["Cache-Control"] == "no-store"
    assert_event("offers.letter.viewed", count=1)
    dl = o.client.get(f"{o.base}/offer/pdf?download=1")
    assert "attachment" in dl["Content-Disposition"]
    assert_event("document.downloaded", count=1)


def test_public_routes_need_a_trusted_device_and_a_known_token(o, anon_api):
    from rest_framework.test import APIClient

    stranger = APIClient()
    for method, tail, body in (
        ("get", "offer", None),
        ("get", "offer/pdf", None),
        ("post", "offer/accept", {"accept": True, "fullName": o.name}),
        ("post", "offer/decline", {}),
    ):
        call = getattr(stranger, method)
        resp = (
            call(f"{o.base}/{tail}", body, format="json")
            if body is not None
            else call(f"{o.base}/{tail}")
        )
        assert_problem(resp, 401, "OTP_REQUIRED")
        wrong = (
            call(f"/api/v1/public/applications/nope/{tail}", body, format="json")
            if body is not None
            else call(f"/api/v1/public/applications/nope/{tail}")
        )
        assert_problem(wrong, 404, "NOT_FOUND")
    assert OfferLetter.objects.get(pk=o.letter.pk).state == "released"


def test_the_path_token_never_reaches_the_idempotency_store(o):
    from core.models import IdempotencyRecord

    resp = o.client.post(
        f"{o.base}/offer/accept",
        {"accept": True, "fullName": o.name},
        format="json",
        HTTP_IDEMPOTENCY_KEY="u27-accept-key-0001",
    )
    assert resp.status_code == 200
    assert not IdempotencyRecord.objects.filter(path__contains=o.token).exists()


# --- accept ---------------------------------------------------------------------------------------


def test_accept_hires_the_candidate_and_records_time_ip_and_name(o):
    job = o.p.job
    before = job.hired_count
    resp = accept(o, name=f"  {o.name.upper()}  ")
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert body["state"] == "accepted" and body["canRespond"] is False
    letter = OfferLetter.objects.get(pk=o.letter.pk)
    assert letter.state == "accepted" and letter.accepted_name == o.name.upper()
    assert letter.responded_at is not None and letter.responded_ip
    o.app.refresh_from_db()
    assert o.app.stage == "hired" and not o.app.is_open
    job.refresh_from_db()
    assert job.hired_count == before + 1
    move = StageMove.objects.filter(application=o.app).order_by("-created_at", "-id").first()
    assert (move.from_stage, move.to_stage, move.source) == ("offer", "hired", "offers.accept")
    event = Event.objects.get(event_type="offers.letter.accepted")
    assert event.payload["after"] == {"stage": "hired", "offer": "accepted"}
    assert o.name not in str(event.payload)
    note = Notification.objects.filter(type="offer.accepted")
    assert note.filter(user=o.hm).count() == 1
    assert_no_internal_fields(body)


def test_a_wrong_name_or_an_unticked_box_is_refused(o):
    wrong = accept(o, name="Somebody Else")
    body = assert_problem(wrong, 400, "VALIDATION_ERROR")
    assert "fullName" in body["fieldErrors"]
    assert "fullName" in assert_problem(accept(o, name=""), 400, "VALIDATION_ERROR")["fieldErrors"]
    unticked = o.client.post(
        f"{o.base}/offer/accept", {"accept": False, "fullName": o.name}, format="json"
    )
    assert "accept" in assert_problem(unticked, 400, "VALIDATION_ERROR")["fieldErrors"]
    assert OfferLetter.objects.get(pk=o.letter.pk).state == "released"
    o.app.refresh_from_db()
    assert o.app.stage == "offer"


def test_accept_twice_is_refused(o):
    assert accept(o).status_code == 200
    assert_problem(accept(o), 409, "OFFER_NOT_OPEN")
    assert Notification.objects.filter(type="offer.accepted", user=o.hm).count() == 1
    assert StageMove.objects.filter(application=o.app, source="offers.accept").count() == 1
    o.p.job.refresh_from_db()
    assert o.p.job.hired_count == 1


def test_accept_after_withdraw_is_refused(o):
    from apps.offers.models import OfferLetter as Letter

    Letter.objects.filter(pk=o.letter.pk).update(state="withdrawn", withdrawn_at=timezone.now())
    Application.objects.filter(pk=o.app.pk).update(stage="documents")
    assert_problem(accept(o), 409, "OFFER_NOT_OPEN")
    assert_problem(decline(o), 409, "OFFER_NOT_OPEN")
    body = o.client.get(f"{o.base}/offer").json()
    assert body["state"] == "withdrawn" and body["canRespond"] is False
    assert body["documentPath"] is None
    assert o.client.get(f"{o.base}/offer/pdf").status_code == 404


def test_accept_after_the_candidate_withdrew_the_application_is_refused(o):
    Application.objects.filter(pk=o.app.pk).update(
        stage="withdrawn", is_open=False, withdrawn_at=timezone.now()
    )
    assert_problem(accept(o), 409, "OFFER_NOT_OPEN")


def test_a_revised_letter_replaces_the_old_one_for_the_candidate(o):
    OfferLetter.objects.filter(pk=o.letter.pk).update(state="superseded")
    from apps.offers.factories import OfferLetterFactory

    OfferLetterFactory(
        application=o.app,
        template=o.letter.template,
        reference_no="VDTC/HR/OL/2026-27/0008",
        designation="Senior Associate",
        released_by=o.hm,
        supersedes=OfferLetter.objects.get(pk=o.letter.pk),
    )
    body = o.client.get(f"{o.base}/offer").json()
    assert body["referenceNo"].endswith("0008") and body["designation"] == "Senior Associate"
    assert accept(o).status_code == 200
    assert OfferLetter.objects.get(reference_no__endswith="0008").state == "accepted"


def test_answer_attempts_are_throttled(o):
    codes = [
        accept(o, name="Wrong Person").status_code
        for _ in range(candidate_service.ANSWER_ATTEMPTS_PER_HOUR + 2)
    ]
    assert 429 in codes


# --- F04 openings filled ----------------------------------------------------------------------------


def test_filling_the_last_opening_notifies_once_and_does_not_close_the_job(o):
    job = o.p.job
    job.openings = 1
    job.save()
    assert accept(o).status_code == 200
    filled = Notification.objects.filter(type="job.openings_filled")
    assert filled.filter(user=o.hm).count() == 1
    assert filled.filter(user=o.p.hr).count() == 1  # the HR admin too
    assert filled.count() == 2
    job.refresh_from_db()
    assert job.state == "published"  # no auto-close
    assert assert_event("offers.letter.accepted", count=1) is None


def test_no_openings_filled_notice_while_openings_remain(o):
    job = o.p.job
    job.openings = 3
    job.save()
    assert accept(o).status_code == 200
    assert not Notification.objects.filter(type="job.openings_filled").exists()


# --- decline --------------------------------------------------------------------------------------


def test_decline_moves_to_offer_declined_and_notifies(o):
    resp = decline(o, reason="Accepted another offer")
    assert resp.status_code == 200, resp.content
    assert resp.json()["state"] == "declined" and resp.json()["canRespond"] is False
    letter = OfferLetter.objects.get(pk=o.letter.pk)
    assert letter.state == "declined" and letter.response_reason == "Accepted another offer"
    assert letter.responded_at is not None and letter.responded_ip
    o.app.refresh_from_db()
    assert o.app.stage == "offer_declined"
    move = StageMove.objects.filter(application=o.app).order_by("-created_at", "-id").first()
    assert (move.to_stage, move.source) == ("offer_declined", "offers.decline")
    assert Notification.objects.filter(type="offer.declined", user=o.hm).count() == 1
    assert_event("offers.letter.declined", count=1)


def test_decline_without_a_reason_and_twice(o):
    assert decline(o).status_code == 200
    assert_problem(decline(o), 409, "OFFER_NOT_OPEN")
    assert_problem(accept(o), 409, "OFFER_NOT_OPEN")
    assert Notification.objects.filter(type="offer.declined", user=o.hm).count() == 1


def test_a_long_reason_is_refused(o):
    body = assert_problem(decline(o, reason="x" * 501), 400, "VALIDATION_ERROR")
    assert "reason" in body["fieldErrors"]


def test_accepting_queues_the_hiring_record_once(o, on_commit, monkeypatch):
    calls = []
    monkeypatch.setattr(
        candidate_service,
        "generate_hiring_record",
        SimpleNamespace(delay=lambda **kw: calls.append(kw)),
    )
    with on_commit():
        assert accept(o).status_code == 200
    assert calls == [{"application_id": str(o.app.pk)}]
    assert generate_hiring_record is not None


# --- a closed application takes the unanswered letter away (review L5) --------------------------------


@pytest.mark.parametrize("stage", ["rejected", "withdrawn"])
def test_the_unanswered_letter_of_a_closed_application_is_not_downloadable(o, stage):
    extra = (
        {"stage_before_rejection": "offer"}
        if stage == "rejected"
        else {"withdrawn_at": timezone.now()}
    )
    Application.objects.filter(pk=o.app.pk).update(stage=stage, is_open=False, **extra)
    assert o.client.get(f"{o.base}/offer/pdf").status_code == 404
    assert o.client.get(f"{o.base}/offer/pdf?download=1").status_code == 404
    body = o.client.get(f"{o.base}/offer").json()
    assert body["documentPath"] is None and body["canRespond"] is False


@pytest.mark.parametrize("answer", [accept, decline])
def test_an_accepted_or_declined_letter_stays_downloadable(o, answer):
    assert answer(o).status_code == 200  # the application is closed (hired / declined) now
    assert o.client.get(f"{o.base}/offer/pdf").status_code == 200


def test_decline_event_records_reason_source(o, company):
    from apps.masters.models import ReasonOption

    ReasonOption.objects.create(company=company, category="offer_decline", label="Better offer")
    assert decline(o, reason="Better offer").status_code == 200
    event = Event.objects.get(event_type="offers.letter.declined")
    assert event.payload["reason_source"] == "list"


def test_decline_without_a_reason_leaves_reason_source_out(o):
    assert decline(o).status_code == 200
    event = Event.objects.get(event_type="offers.letter.declined")
    assert "reason_source" not in event.payload and event.payload["has_reason"] is False


def test_an_inactive_company_does_not_offer_the_reply_buttons(o):
    """U61 (AS-281): the flag must match what the server will accept."""
    assert o.client.get(f"{o.base}/offer").json()["canRespond"] is True
    o.app.company.__class__.objects.filter(pk=o.app.company_id).update(status="inactive")
    body = o.client.get(f"{o.base}/offer").json()
    assert body["canRespond"] is False
    assert_problem(accept(o), 409, "COMPANY_INACTIVE")
