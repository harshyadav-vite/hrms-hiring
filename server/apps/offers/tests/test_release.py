"""Preview and release of offer letters (U27 C1)."""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine
from django.utils import timezone

from apps.applications.models import Application, StageMove
from apps.documents.models import DocumentRequest
from apps.masters.models import Signatory
from apps.offers import letters
from apps.offers.models import JobOfferTemplate, OfferLetter, OfferPreview
from core import storage
from core.models import Event, OutboundMessage, Sequence
from core.pdf import docx_text
from core.sequences import financial_year, ist_today, offer_reference
from core.testing.asserts import (
    assert_event,
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)

from .conftest import (
    LETTER,
    inputs,
    make_template,
    preview,
    previewed_and_released,
    release,
    url,
)

pytestmark = pytest.mark.django_db


# --- the gate -------------------------------------------------------------------------------------


def test_preview_and_release_need_documents_verified(api, w, converted):
    DocumentRequest.objects.filter(application=w.app).update(state="sent", verified_at=None)
    resp = preview(api, w)
    assert_problem(resp, 409, "DOCUMENTS_NOT_VERIFIED")
    assert converted.calls == 0
    resp = release(api, w, "00000000-0000-4000-8000-000000000001")
    assert resp.status_code == 404  # an unknown preview


def test_a_release_with_a_preview_but_unverified_documents_is_refused(api, w, converted):
    pv = preview(api, w)
    assert pv.status_code == 201
    DocumentRequest.objects.filter(application=w.app).update(state="submitted", verified_at=None)
    resp = release(api, w, pv.json()["previewId"])
    assert_problem(resp, 409, "DOCUMENTS_NOT_VERIFIED")
    assert not OfferLetter.objects.exists()
    w.app.refresh_from_db()
    assert w.app.stage == "documents"


def test_wrong_stage_is_refused(api, w, converted):
    Application.objects.filter(pk=w.app.pk).update(stage="interview")
    assert_problem(preview(api, w), 409, "DOCUMENTS_NOT_VERIFIED")


def test_closed_applications_are_refused(api, w, converted):
    Application.objects.filter(pk=w.app.pk).update(
        stage="withdrawn", is_open=False, withdrawn_at=timezone.now()
    )
    assert_problem(preview(api, w), 409, "STATE_NOT_ALLOWED")


def test_a_job_without_a_template_is_refused(api, w, converted):
    JobOfferTemplate.objects.filter(job_post=w.job).delete()
    assert_problem(preview(api, w), 409, "OFFER_TEMPLATE_MISSING")


# --- preview --------------------------------------------------------------------------------------


def test_letter_preview_holds_no_transaction_during_the_conversion(api, w, converted, monkeypatch):
    """M2: no request transaction is open while LibreOffice runs (see the template preview test)."""
    from django.db import connection

    depth: list[int] = []
    real = letters.docx_to_pdf

    def watching(data, **kwargs):
        depth.append(len(connection.savepoint_ids))
        return real(data, **kwargs)

    monkeypatch.setattr(letters, "docx_to_pdf", watching)
    assert preview(api, w).status_code == 201
    assert depth == [0]


def test_preview_fills_the_template_without_using_a_reference_number(api, w, converted):
    before = Sequence.objects.count()
    resp = preview(api, w)
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert set(body) >= {"previewId", "documentId", "warnings"}
    assert body["warnings"] == []
    text = docx_text(converted.docx[-1])
    assert "Reference: (assigned on release)" in text
    assert f"Date: {letters.fmt_date_long(ist_today())}" in text
    assert "Dear " + w.candidate.full_name + "," in text
    joining = ist_today() + dt.timedelta(days=30)
    assert f"Please join on {letters.fmt_date_long(joining)} and accept by " in " ".join(text)
    assert Sequence.objects.count() == before  # previews never consume numbers (AS-20)
    row = OfferPreview.objects.get(pk=body["previewId"])
    assert row.template_id == w.template.pk and len(row.inputs_hash) == 64
    view = api(w.hm).get(f"/api/v1/c/vdtc/documents/{body['documentId']}/view")
    assert view.status_code == 200 and view["Content-Type"] == "application/pdf"
    assert_event("offers.letter.previewed", count=1)


def test_accept_by_defaults_to_seven_days(api, w, converted):
    body = inputs(w)
    del body["acceptBy"]
    resp = api(w.hm).post(url(w, "offer-letter/preview"), body, format="json")
    assert resp.status_code == 201
    accept = ist_today() + dt.timedelta(days=7)
    assert letters.fmt_date_long(accept) in " ".join(docx_text(converted.docx[-1]))


def test_input_validation(api, w, converted):
    today = ist_today()
    for over, field in (
        ({"designation": "   "}, "designation"),
        ({"designation": "x" * 201}, "designation"),
        ({"joiningDate": (today - dt.timedelta(days=1)).isoformat()}, "joiningDate"),
        ({"acceptBy": (today - dt.timedelta(days=1)).isoformat()}, "acceptBy"),
        (
            {
                "acceptBy": (today + dt.timedelta(days=10)).isoformat(),
                "joiningDate": (today + dt.timedelta(days=9)).isoformat(),
            },
            "joiningDate",
        ),
        ({"senderId": "00000000-0000-4000-8000-000000000009"}, "senderId"),
    ):
        resp = preview(api, w, **over)
        body = assert_problem(resp, 400, "VALIDATION_ERROR")
        assert field in body["fieldErrors"], (over, body)
    assert converted.calls == 0


@pytest.mark.parametrize(
    "designation",
    [
        "Associate CTC 6 LPA",
        "Associate with salary",
        "Associate Rs. 50,000",
        "Associate INR 40000",
        "Associate stipend",
        "Associate per annum",
        "Associate allowance",
        "Associate gross",
        "Associate basic pay",
        "Associate take-home",
        "Associate 5 lakh",
        "Associate compensation",
        "Associate remuneration",
        "Associate ₹ 5,00,000",
    ],
)
def test_salary_words_in_the_inputs_are_refused_with_the_lines(api, w, converted, designation):
    resp = preview(api, w, designation=designation)
    body = assert_problem(resp, 400, "SALARY_WORDS_FOUND")
    lines = body["fieldErrors"]["lines"]
    assert any(designation.split(" ", 1)[1] in line for line in lines), lines
    assert converted.calls == 0
    assert not OfferPreview.objects.exists()


def test_salary_words_in_the_signatory_are_refused(api, w, converted):
    resp = preview(api, w, signatoryTitle="Partner, CTC 12 LPA")
    assert_problem(resp, 400, "SALARY_WORDS_FOUND")


def test_a_template_that_slipped_past_its_check_is_still_caught_when_filled(api, w, converted):
    bad = make_template(w.company, name="Bad", lines=[*LETTER, "Includes gross pay."])
    JobOfferTemplate.objects.filter(job_post=w.job).update(template=bad)
    resp = preview(api, w)
    body = assert_problem(resp, 400, "SALARY_WORDS_FOUND")
    assert body["fieldErrors"]["lines"] == ["Includes gross pay."]


def test_a_template_that_failed_its_check_cannot_be_used(api, w, converted):
    w.template.salary_check_passed = False
    w.template.save()
    assert_problem(preview(api, w), 409, "OFFER_TEMPLATE_MISSING")


def test_draft_templates_warn_on_preview_and_refuse_release(api, w, converted):
    w.template.is_draft_seed = True
    w.template.save()
    pv = preview(api, w)
    assert pv.status_code == 201
    assert pv.json()["warnings"] == ["DRAFT_TEMPLATE"]
    assert_problem(release(api, w, pv.json()["previewId"]), 409, "TEMPLATE_IS_DRAFT")
    assert not OfferLetter.objects.exists()


def test_previews_are_rate_limited(api, w, converted):
    # fixed one-minute windows: stay inside one (a past moment, signed in inside it)
    with time_machine.travel(dt.datetime(2026, 12, 1, 10, 0, 5, tzinfo=dt.UTC), tick=False):
        client = api(w.hm)
        body = inputs(w)
        for _ in range(letters.PREVIEWS_PER_MINUTE):
            assert (
                client.post(url(w, "offer-letter/preview"), body, format="json").status_code == 201
            )
        assert_problem(
            client.post(url(w, "offer-letter/preview"), body, format="json"), 429, "RATE_LIMITED"
        )


# --- release --------------------------------------------------------------------------------------


def test_release_assigns_the_reference_moves_the_stage_and_emails_the_candidate(api, w, converted):
    pv, rel = previewed_and_released(api, w)
    letter = OfferLetter.objects.get(application=w.app)
    fy = financial_year(ist_today())
    assert letter.reference_no == f"VDTC/HR/OL/{fy}/0001"
    assert rel["letter"]["referenceNo"] == letter.reference_no and rel["warnings"] == []
    assert letter.state == "released" and letter.released_by_id == w.hm.pk
    assert letter.template_id == w.template.pk and letter.designation == "Audit Associate"
    w.app.refresh_from_db()
    assert w.app.stage == "offer"
    move = StageMove.objects.filter(application=w.app).order_by("-created_at", "-id").first()
    assert (move.from_stage, move.to_stage, move.source) == ("documents", "offer", "offers.release")
    # the letter equals the preview except for the reference number (AS-20)
    preview_text, letter_text = (docx_text(d) for d in converted.docx[-2:])
    diff = [(a, b) for a, b in zip(preview_text, letter_text, strict=True) if a != b]
    assert diff == [("Reference: (assigned on release)", f"Reference: {letter.reference_no}")]
    # one email, with the PDF attached and the status link
    message = OutboundMessage.objects.get(application_id=w.app.pk, email_type="offer_letter")
    assert message.to == [w.candidate.email] and message.sender_id == w.sender.pk
    assert [a["document_id"] for a in message.attachments] == [str(letter.pdf_id)]
    assert "https://careers.test/status/u27-token" in message.body_html
    assert letter.reference_no in message.body_html
    assert storage.read_bytes(letter.pdf).startswith(b"%PDF")
    event = Event.objects.get(event_type="offers.letter.released")
    assert event.payload["before"]["stage"] == "documents"
    assert event.payload["after"] == {"stage": "offer", "offer": "released"}
    assert "salary" not in str(event.payload).lower()


def test_release_twice_with_the_same_preview_is_refused_and_sends_one_email(api, w, converted):
    pv = preview(api, w).json()
    first = release(api, w, pv["previewId"])
    assert first.status_code == 201
    second = release(api, w, pv["previewId"])
    assert_problem(second, 409, "STATE_NOT_ALLOWED")
    assert OfferLetter.objects.filter(application=w.app).count() == 1
    assert OutboundMessage.objects.filter(email_type="offer_letter").count() == 1
    assert_event("offers.letter.released", count=1)


def test_reference_numbers_run_per_company_and_financial_year(api, w, converted, full_pipeline):
    pv = preview(api, w).json()
    assert release(api, w, pv["previewId"]).status_code == 201
    # a second candidate on another job of the same company gets the next number
    p2 = full_pipeline("documents", company=w.company)
    DocumentRequest.objects.filter(pk=p2.document_request.pk).update(
        state="verified", verified_at=timezone.now()
    )
    JobOfferTemplate.objects.create(job_post=p2.job, template=w.template)
    w2 = type(w)(**{**vars(w), "app": p2.application, "job": p2.job, "hm": p2.hiring_manager})
    pv2 = preview(api, w2).json()
    assert release(api, w2, pv2["previewId"]).status_code == 201
    numbers = sorted(OfferLetter.objects.values_list("reference_no", flat=True))
    fy = financial_year(ist_today())
    assert numbers == [f"VDTC/HR/OL/{fy}/0001", f"VDTC/HR/OL/{fy}/0002"]
    # April starts a new year; the other company has its own run
    assert offer_reference(company_code="VDTC", on=dt.date(2027, 4, 1)).endswith("2027-28/0001")
    assert offer_reference(company_code="VITE", on=ist_today()).endswith(f"{fy}/0001")


def test_a_failed_conversion_leaves_no_gap_and_no_half_release(api, w, converted):
    pv = preview(api, w).json()
    converted.extra = ["Annual CTC applies."]  # the final PDF mentions pay
    resp = release(api, w, pv["previewId"])
    assert_problem(resp, 400, "SALARY_WORDS_FOUND")
    assert not OfferLetter.objects.exists()
    w.app.refresh_from_db()
    assert w.app.stage == "documents"
    assert not OutboundMessage.objects.filter(email_type="offer_letter").exists()
    converted.extra = []
    again = release(api, w, pv["previewId"])
    assert again.status_code == 201
    assert OfferLetter.objects.get().reference_no.endswith("/0001")  # the number was not used up


def test_a_changed_input_after_the_preview_is_refused(api, w, converted):
    pv = preview(api, w).json()
    w.candidate.full_name = "Someone Else"
    w.candidate.save()
    assert_problem(release(api, w, pv["previewId"]), 409, "PREVIEW_STALE")
    assert not OfferLetter.objects.exists()


def test_a_changed_template_choice_after_the_preview_is_refused(api, w, converted):
    pv = preview(api, w).json()
    newer = make_template(w.company, name="Standard", version=2)
    assert newer.version == 2
    assert_problem(release(api, w, pv["previewId"]), 409, "PREVIEW_STALE")


def test_a_preview_of_an_earlier_day_is_refused(api, w, converted):
    pv = preview(api, w).json()
    row = OfferPreview.objects.get(pk=pv["previewId"])
    row.inputs = {**row.inputs, "offer_date": (ist_today() - dt.timedelta(days=1)).isoformat()}
    row.save()
    assert_problem(release(api, w, pv["previewId"]), 409, "PREVIEW_STALE")


def test_a_preview_of_another_application_is_not_found(api, w, converted, full_pipeline):
    other = full_pipeline("documents", company=w.company)
    pv = preview(api, w).json()
    resp = api(w.hm).post(
        f"{'/api/v1/c/vdtc'}/applications/{other.application.pk}/offer-letter/release",
        {"previewId": pv["previewId"]},
        format="json",
    )
    assert resp.status_code == 404


def test_openings_exceeded_warns_but_does_not_block(api, w, converted, full_pipeline):
    w.job.openings = 1
    w.job.save()
    other = full_pipeline("hired", job=w.job)  # an accepted letter already uses the opening
    assert OfferLetter.objects.filter(application=other.application, state="accepted").exists()
    pv = preview(api, w)
    assert pv.status_code == 201 and pv.json()["warnings"] == ["OPENINGS_EXCEEDED"]
    rel = release(api, w, pv.json()["previewId"])
    assert rel.status_code == 201 and rel.json()["warnings"] == ["OPENINGS_EXCEEDED"]
    assert OfferLetter.objects.filter(application=w.app, state="released").exists()


def test_no_warning_while_openings_remain(api, w, converted):
    assert preview(api, w).json()["warnings"] == []


# --- permissions ----------------------------------------------------------------------------------


def test_permission_matrix_for_preview_and_release(
    api, w, converted, recruiter, hr_admin, panel_user, outsider
):
    for tail, body in (
        ("offer-letter/preview", {}),
        ("offer-letter/release", {"previewId": "00000000-0000-4000-8000-000000000001"}),
    ):
        assert_permission_matrix(
            url(w, tail),
            "post",
            allowed=[w.hm],
            denied=[recruiter, hr_admin, panel_user],
            data_factory=lambda user, body=body: body,
        )
        assert_other_company_denied(api(outsider), "post", url(w, tail), body)
    assert converted.calls == 0


def test_a_hiring_manager_of_another_department_cannot_release(
    api, w, converted, make_user, company
):
    stranger = make_user(company=company, roles=["hiring_manager"])
    assert (
        api(stranger).post(url(w, "offer-letter/preview"), inputs(w), format="json").status_code
        == 404
    )


def test_release_is_never_idempotency_free(api, w, converted):
    """A repeated request with the same Idempotency-Key replays the stored answer: one letter."""
    pv = preview(api, w).json()
    kw = {"HTTP_IDEMPOTENCY_KEY": "u27-release-key-0001"}
    body = {"previewId": pv["previewId"]}
    first = api(w.hm).post(url(w, "offer-letter/release"), body, format="json", **kw)
    second = api(w.hm).post(url(w, "offer-letter/release"), body, format="json", **kw)
    assert first.status_code == second.status_code == 201
    assert OfferLetter.objects.filter(application=w.app).count() == 1
    assert first.json() == second.json()


# --- real LibreOffice (slow; run with -m libreoffice) -----------------------------------------------


@pytest.mark.libreoffice
def test_release_with_real_libreoffice_makes_a_pdf_with_the_reference_and_no_placeholders(
    api, w, monkeypatch
):
    from core.pdf import convert, pdf_text

    real = convert.docx_to_pdf
    monkeypatch.setattr(letters, "docx_to_pdf", lambda data, **kw: real(data, timeout=400))
    pv, rel = previewed_and_released(api, w)
    letter = OfferLetter.objects.get(pk=rel["letter"]["id"])
    data = storage.read_bytes(letter.pdf)
    assert storage.is_valid_pdf(data)
    text = " ".join(pdf_text(data))
    assert letter.reference_no in text
    assert w.candidate.full_name in text
    assert "{{" not in text and "(assigned on release)" not in text


# --- signatory master (U53 C3) ----------------------------------------------------------------------


def _signatory(company, name="Anita Rao", title="Chief People Officer", **kw):
    return Signatory.objects.create(company=company, name=name, title=title, **kw)


def test_a_chosen_signatory_is_copied_into_the_letter_and_the_snapshot_survives_edits(
    api, w, converted
):
    row = _signatory(w.company)
    pv, rel = previewed_and_released(api, w, signatoryId=str(row.pk))
    text = " ".join(docx_text(converted.docx[-1]))
    assert "Anita Rao" in text and "Chief People Officer" in text
    stored = OfferPreview.objects.get(pk=pv["previewId"]).inputs["letter"]
    assert stored["signatory_id"] == str(row.pk)
    assert (stored["signatory_name"], stored["signatory_title"]) == (
        "Anita Rao",
        "Chief People Officer",
    )
    event = Event.objects.get(event_type="offers.letter.released")
    assert event.payload["signatory_name"] == "Anita Rao"
    assert event.payload["signatory_title"] == "Chief People Officer"
    # editing or switching off the master later never touches what was released
    Signatory.objects.filter(pk=row.pk).update(name="Someone Else", status="inactive")
    event.refresh_from_db()
    assert event.payload["signatory_name"] == "Anita Rao"
    assert OfferPreview.objects.get(pk=pv["previewId"]).inputs["letter"]["signatory_name"] == (
        "Anita Rao"
    )
    assert rel["letter"]["referenceNo"]


def test_a_signatory_row_wins_over_typed_name_and_title(api, w, converted):
    row = _signatory(w.company)
    resp = preview(
        api, w, signatoryId=str(row.pk), signatoryName="Typed Name", signatoryTitle="Typed Title"
    )
    assert resp.status_code == 201, resp.content
    text = " ".join(docx_text(converted.docx[-1]))
    assert "Anita Rao" in text and "Typed Name" not in text


def test_a_signatory_of_another_company_is_refused(api, w, converted, other_company):
    foreign = _signatory(other_company, name="Foreign Signer")
    resp = preview(api, w, signatoryId=str(foreign.pk))
    body = assert_problem(resp, 400, "VALIDATION_ERROR")
    assert "signatoryId" in body["fieldErrors"]
    assert "Foreign Signer" not in resp.content.decode()
    assert converted.calls == 0 and not OfferPreview.objects.exists()


@pytest.mark.parametrize("value", ["not-a-uuid", "00000000-0000-4000-8000-000000000009"])
def test_an_unknown_signatory_id_is_refused(api, w, converted, value):
    resp = preview(api, w, signatoryId=value)
    body = assert_problem(resp, 400, "VALIDATION_ERROR")
    assert "signatoryId" in body["fieldErrors"]


def test_an_inactive_signatory_is_refused(api, w, converted):
    row = _signatory(w.company, status="inactive")
    resp = preview(api, w, signatoryId=str(row.pk))
    body = assert_problem(resp, 400, "VALIDATION_ERROR")
    assert "signatoryId" in body["fieldErrors"]


def test_a_signatory_switched_off_between_preview_and_release_is_refused(api, w, converted):
    row = _signatory(w.company)
    pv = preview(api, w, signatoryId=str(row.pk))
    assert pv.status_code == 201, pv.content
    Signatory.objects.filter(pk=row.pk).update(status="inactive")
    resp = release(api, w, pv.json()["previewId"])
    body = assert_problem(resp, 400, "VALIDATION_ERROR")
    assert "signatoryId" in body["fieldErrors"]
    assert not OfferLetter.objects.exists()
    w.app.refresh_from_db()
    assert w.app.stage == "documents"
    # the user picks again: a new preview with an active signatory releases fine
    other = _signatory(w.company, name="Vikram Seth", title="Partner")
    _, rel = previewed_and_released(api, w, signatoryId=str(other.pk))
    assert rel["letter"]["referenceNo"]


def test_a_null_or_blank_signatory_id_uses_the_fallback(api, w, converted):
    for value in (None, ""):
        resp = preview(api, w, signatoryId=value)
        assert resp.status_code == 201, resp.content
    assert "HR Team" in " ".join(docx_text(converted.docx[-1]))


def test_a_signatory_who_needs_the_master_is_still_a_release_permission_matter(api, w, converted):
    row = _signatory(w.company)
    # a user without offers.release cannot use the field at all
    resp = api(w.recruiter).post(
        url(w, "offer-letter/preview"), inputs(w, signatoryId=str(row.pk)), format="json"
    )
    assert resp.status_code in (403, 404)


def test_an_over_long_fallback_name_is_cut_instead_of_failing(api, w, converted):
    w.sender.from_name = "N" * 150
    w.sender.save(update_fields=["from_name"])
    resp = preview(api, w)
    assert resp.status_code == 201, resp.content
    stored = OfferPreview.objects.get(pk=resp.json()["previewId"]).inputs["letter"]
    assert stored["signatory_name"] == "N" * 120


def test_typed_over_long_signatory_text_is_still_refused(api, w, converted):
    resp = preview(api, w, signatoryName="N" * 121)
    body = assert_problem(resp, 400, "VALIDATION_ERROR")
    assert "signatoryName" in body["fieldErrors"]
