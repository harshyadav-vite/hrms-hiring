"""Revise and withdraw an offer letter (U27 C2)."""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine
from django.utils import timezone

from apps.applications.models import Application, StageMove
from apps.documents import selectors as document_selectors
from apps.masters.models import Signatory
from apps.offers import letters
from apps.offers.models import OfferLetter, OfferPreview
from core.models import Event, OutboundMessage
from core.pdf import docx_text
from core.sequences import ist_today
from core.testing.asserts import (
    assert_event,
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)

from .conftest import preview, previewed_and_released, release, url

pytestmark = pytest.mark.django_db


def revise(api, w, letter_id, preview_id, user=None, **body):
    payload = {"reason": "Joining date moved", "previewId": preview_id, **body}
    return api(user or w.hm).post(
        f"/api/v1/c/vdtc/offer-letters/{letter_id}/revise", payload, format="json"
    )


def withdraw(api, w, letter_id, user=None, reason="Role put on hold"):
    return api(user or w.hm).post(
        f"/api/v1/c/vdtc/offer-letters/{letter_id}/withdraw", {"reason": reason}, format="json"
    )


@pytest.fixture
def released(api, w, converted):
    _, rel = previewed_and_released(api, w)
    return rel["letter"]["id"]


# --- revise ---------------------------------------------------------------------------------------


def test_revise_creates_a_superseding_letter_and_emails_again(api, w, converted, released):
    new_date = (ist_today() + dt.timedelta(days=45)).isoformat()
    pv = preview(api, w, joiningDate=new_date).json()
    assert pv["warnings"] == []  # revising does not count as another opening
    resp = revise(api, w, released, pv["previewId"], joiningDate=new_date)
    assert resp.status_code == 201, resp.content
    new = OfferLetter.objects.get(pk=resp.json()["letter"]["id"])
    old = OfferLetter.objects.get(pk=released)
    assert old.state == "superseded" and new.state == "released"
    assert new.supersedes_id == old.pk and new.revise_reason == "Joining date moved"
    assert new.reference_no != old.reference_no and new.reference_no.endswith("/0002")
    assert new.joining_date.isoformat() == new_date and old.joining_date.isoformat() != new_date
    assert OutboundMessage.objects.filter(email_type="offer_letter").count() == 2
    w.app.refresh_from_db()
    assert w.app.stage == "offer"  # a revision is not a stage move
    assert StageMove.objects.filter(application=w.app, to_stage="offer").count() == 1
    event = Event.objects.get(event_type="offers.letter.revised")
    assert event.payload["before"]["letter_id"] == str(old.pk)
    assert event.payload["after"]["letter_id"] == str(new.pk)
    assert event.payload["reason"] == "Joining date moved"
    assert "Reference: " + new.reference_no in docx_text(converted.docx[-1])


def test_revise_with_a_different_signatory_records_the_snapshot_in_the_event(
    api, w, converted, released
):
    first = Signatory.objects.create(company=w.company, name="Anita Rao", title="CPO")
    second = Signatory.objects.create(company=w.company, name="Vikram Seth", title="Partner")
    pv = preview(api, w, signatoryId=str(first.pk)).json()
    resp = revise(api, w, released, pv["previewId"])
    assert resp.status_code == 201, resp.content
    event = Event.objects.get(event_type="offers.letter.revised")
    assert event.payload["after"]["signatory_id"] == str(first.pk)
    assert event.payload["after"]["signatory_name"] == "Anita Rao"
    new_id = resp.json()["letter"]["id"]
    # a second revision with another signatory: the snapshot follows the preview, not the master
    pv2 = preview(api, w, signatoryId=str(second.pk)).json()
    resp2 = revise(api, w, new_id, pv2["previewId"], reason="Signer changed")
    assert resp2.status_code == 201, resp2.content
    last = Event.objects.filter(event_type="offers.letter.revised").order_by("-occurred_at").first()
    assert last.payload["after"]["signatory_name"] == "Vikram Seth"
    assert last.payload["after"]["signatory_title"] == "Partner"
    Signatory.objects.filter(pk=second.pk).update(name="Renamed")
    last.refresh_from_db()
    assert last.payload["after"]["signatory_name"] == "Vikram Seth"


def test_a_signatory_switched_off_before_revise_is_refused_and_the_preview_is_kept(
    api, w, converted, released
):
    row = Signatory.objects.create(company=w.company, name="Anita Rao", title="CPO")
    pv = preview(api, w, signatoryId=str(row.pk)).json()
    Signatory.objects.filter(pk=row.pk).update(status="inactive")
    resp = revise(api, w, released, pv["previewId"])
    body = assert_problem(resp, 400, "VALIDATION_ERROR")
    assert "signatoryId" in body["fieldErrors"]
    assert OfferLetter.objects.get(pk=released).state == "released"
    assert OfferPreview.objects.get(pk=pv["previewId"]).used_at is None


def test_the_released_letter_row_is_never_edited_in_place(api, w, converted, released):
    before = OfferLetter.objects.get(pk=released)
    pv = preview(api, w, designation="Senior Associate").json()
    revise(api, w, released, pv["previewId"])
    after = OfferLetter.objects.get(pk=released)
    assert (after.designation, after.reference_no, after.pdf_id) == (
        before.designation,
        before.reference_no,
        before.pdf_id,
    )
    assert OfferLetter.objects.get(supersedes=after).designation == "Senior Associate"


def test_revise_needs_a_reason_and_a_matching_preview(api, w, converted, released):
    pv = preview(api, w).json()
    body = assert_problem(
        revise(api, w, released, pv["previewId"], reason="  "), 400, "VALIDATION_ERROR"
    )
    assert "reason" in body["fieldErrors"]
    assert_problem(
        revise(api, w, released, pv["previewId"], designation="Partner"), 409, "PREVIEW_STALE"
    )
    assert OfferLetter.objects.filter(application=w.app).count() == 1


def test_revise_runs_twice_safely(api, w, converted, released):
    pv = preview(api, w, designation="Senior Associate").json()
    assert revise(api, w, released, pv["previewId"]).status_code == 201
    again = revise(api, w, released, pv["previewId"])
    assert_problem(again, 409, "STATE_NOT_ALLOWED")  # the old letter is superseded now
    assert OfferLetter.objects.filter(application=w.app).count() == 2
    assert OutboundMessage.objects.filter(email_type="offer_letter").count() == 2


def test_revising_a_withdrawn_letter_is_refused(api, w, converted, released):
    pv = preview(api, w).json()
    assert withdraw(api, w, released).status_code == 200
    assert_problem(revise(api, w, released, pv["previewId"]), 409, "STATE_NOT_ALLOWED")


def test_revising_an_accepted_letter_is_refused(api, w, converted, released):
    pv = preview(api, w).json()
    OfferLetter.objects.filter(pk=released).update(
        state="accepted", responded_at=timezone.now(), accepted_name="Candidate Name"
    )
    Application.objects.filter(pk=w.app.pk).update(stage="hired", is_open=False)
    assert_problem(revise(api, w, released, pv["previewId"]), 409, "STATE_NOT_ALLOWED")


# --- withdraw -------------------------------------------------------------------------------------


def test_withdraw_returns_the_candidate_to_documents_still_verified(api, w, converted, released):
    resp = withdraw(api, w, released)
    assert resp.status_code == 200, resp.content
    assert resp.json()["letter"]["state"] == "withdrawn"
    letter = OfferLetter.objects.get(pk=released)
    assert letter.state == "withdrawn" and letter.withdraw_reason == "Role put on hold"
    assert letter.withdrawn_at is not None
    w.app.refresh_from_db()
    assert w.app.stage == "documents" and w.app.is_open
    assert document_selectors.request_is_verified(w.app.pk)
    move = StageMove.objects.filter(application=w.app).order_by("-created_at", "-id").first()
    assert (move.from_stage, move.to_stage, move.source) == (
        "offer",
        "documents",
        "offers.withdraw",
    )
    event = Event.objects.get(event_type="offers.letter.withdrawn")
    assert event.payload["before"]["stage"] == "offer"
    assert event.payload["after"]["stage"] == "documents"


def test_withdraw_twice_is_refused(api, w, converted, released):
    assert withdraw(api, w, released).status_code == 200
    assert_problem(withdraw(api, w, released), 409, "STATE_NOT_ALLOWED")
    assert_event("offers.letter.withdrawn", count=1)
    assert StageMove.objects.filter(application=w.app, source="offers.withdraw").count() == 1


def test_withdraw_needs_a_reason(api, w, converted, released):
    body = assert_problem(withdraw(api, w, released, reason=""), 400, "VALIDATION_ERROR")
    assert "reason" in body["fieldErrors"]
    assert OfferLetter.objects.get(pk=released).state == "released"


def test_after_a_withdrawal_the_manager_can_release_again(api, w, converted, released):
    assert withdraw(api, w, released).status_code == 200
    pv = preview(api, w, designation="Senior Associate").json()
    rel = release(api, w, pv["previewId"])
    assert rel.status_code == 201, rel.content
    states = sorted(OfferLetter.objects.filter(application=w.app).values_list("state", flat=True))
    assert states == ["released", "withdrawn"]
    w.app.refresh_from_db()
    assert w.app.stage == "offer"


def test_the_manager_can_reject_after_a_withdrawal(api, w, converted, released):
    assert withdraw(api, w, released).status_code == 200
    w.app.refresh_from_db()
    assert w.app.stage == "documents"  # a rejectable open stage again (I07)


def test_withdraw_after_the_candidate_answered_is_refused(api, w, converted, released):
    OfferLetter.objects.filter(pk=released).update(state="declined", responded_at=timezone.now())
    Application.objects.filter(pk=w.app.pk).update(stage="offer_declined", is_open=False)
    assert_problem(withdraw(api, w, released), 409, "STATE_NOT_ALLOWED")


# --- permissions ----------------------------------------------------------------------------------


def test_permission_matrix_revise_and_withdraw(
    api, w, converted, released, recruiter, hr_admin, panel_user, outsider
):
    pid = "00000000-0000-4000-8000-000000000001"
    for tail, body in (
        ("revise", {"reason": "r", "previewId": pid}),
        ("withdraw", {"reason": "r"}),
    ):
        address = f"/api/v1/c/vdtc/offer-letters/{released}/{tail}"
        assert_permission_matrix(
            address,
            "post",
            allowed=[],
            denied=[recruiter, hr_admin, panel_user],
            data_factory=lambda user, body=body: body,
        )
        assert_other_company_denied(api(outsider), "post", address, body)


def test_letters_list_shows_the_chain_and_what_the_manager_may_do(
    api, w, converted, released, recruiter
):
    resp = api(w.hm).get(url(w, "offer-letters"))
    assert resp.status_code == 200
    body = resp.json()
    assert [x["state"] for x in body["letters"]] == ["released"]
    assert body["canRelease"] is True and body["mode"] == "revise"
    assert body["hiringRecord"] is None  # the manager has no hiring_record.view
    assert "salary" not in str(body).lower()
    ro = api(recruiter).get(url(w, "offer-letters")).json()
    assert ro["canRelease"] is False and ro["release"]["eligible"] is False
    assert api(w.hr).get(url(w, "offer-letters")).json()["hiringRecord"] == {"available": False}


# --- a preview makes one letter, revise is throttled (review L2) --------------------------------------


def test_a_preview_is_used_up_by_a_revise(api, w, converted, released):
    pv = preview(api, w, designation="Senior Associate").json()
    first = revise(api, w, released, pv["previewId"])
    assert first.status_code == 201
    assert OfferPreview.objects.get(pk=pv["previewId"]).used_at is not None
    again = revise(api, w, first.json()["letter"]["id"], pv["previewId"])
    assert_problem(again, 409, "PREVIEW_STALE")
    assert OfferLetter.objects.filter(application=w.app).count() == 2
    assert OutboundMessage.objects.filter(email_type="offer_letter").count() == 2


def test_a_used_preview_cannot_release_again_after_a_withdrawal(api, w, converted):
    pv, _ = previewed_and_released(api, w)
    letter = OfferLetter.objects.get(application=w.app, state="released")
    assert withdraw(api, w, letter.pk).status_code == 200
    assert_problem(release(api, w, pv["previewId"]), 409, "PREVIEW_STALE")
    assert OfferLetter.objects.filter(application=w.app).count() == 1


def test_a_failed_revise_does_not_use_the_preview_up(api, w, converted, released):
    pv = preview(api, w, designation="Senior Associate").json()
    converted.extra = ["Annual CTC applies."]  # the final PDF mentions pay: refused, rolled back
    assert_problem(revise(api, w, released, pv["previewId"]), 400, "SALARY_WORDS_FOUND")
    assert OfferPreview.objects.get(pk=pv["previewId"]).used_at is None
    converted.extra = []
    assert revise(api, w, released, pv["previewId"]).status_code == 201


def test_revise_is_rate_limited_per_user(api, w, converted, released):
    # fixed one-minute windows: stay inside one (a past moment, signed in inside it)
    with time_machine.travel(dt.datetime(2026, 12, 1, 10, 0, 5, tzinfo=dt.UTC), tick=False):
        client = api(w.hm)
        url_ = f"/api/v1/c/vdtc/offer-letters/{released}/revise"
        body = {"reason": "Joining date moved", "previewId": "00000000-0000-4000-8000-000000000027"}
        codes = [
            client.post(url_, body, format="json").status_code
            for _ in range(letters.REVISES_PER_MINUTE + 1)
        ]
    assert codes[:-1] == [404] * letters.REVISES_PER_MINUTE and codes[-1] == 429


def test_withdraw_event_and_stage_move_record_reason_source(api, w, converted, released, company):
    from apps.masters.models import ReasonOption

    ReasonOption.objects.create(company=company, category="offer_withdraw", label="Role put on hold")
    assert withdraw(api, w, released).status_code == 200
    assert Event.objects.get(event_type="offers.letter.withdrawn").payload["reason_source"] == "list"
    moved = Event.objects.filter(
        event_type="applications.application.stage_changed", subject_id=w.app.pk
    ).latest("occurred_at")
    assert moved.payload["reason_source"] == "list"
