"""C1 (U30): the interview day to an accepted offer and a hiring record, over HTTP.

One long flow test walks the whole chain (attendance, scores, panel decision, salary forward,
document request, candidate upload, verification, preview, release, accept, hiring record, openings).
The negative paths and the print checks are separate tests that reuse the same steps.
"""

from __future__ import annotations

import re

import pytest
from django.db.models import Count

from apps.assessments.models import AssessmentResult
from apps.documents.models import DocumentRequest
from apps.interviews.models import InterviewDecision
from apps.notifications.models import Notification
from apps.offers.models import HiringRecord, JobOfferTemplate, OfferLetter, OfferPreview
from apps.offers.tasks import generate_hiring_record
from core.models import Event, OutboundMessage
from core.pdf import pdf_text
from core.sequences import financial_year, ist_today
from core.testing.asserts import assert_event, assert_problem
from tests.integration.w4.helpers import (
    AMOUNT,
    LETTER,
    NAME_A,
    attach_resume,
    base,
    build_world,
    candidate_accepts,
    candidate_browser,
    candidate_fills_documents,
    candidate_public,
    candidate_token,
    decide,
    enter_scores,
    forward_salary,
    make_letter_template,
    mark_attendance,
    ok,
    preview,
    release,
    request_documents,
    score_row,
    verify_all,
    withdraw,
)

pytestmark = pytest.mark.django_db

REFERENCE_RE = r"^VDTC/HR/OL/{fy}/\d{{4}}$"


# --- shared steps -----------------------------------------------------------------------------------


def run_to_documents_submitted(api, w):
    """Attendance, scores, decision, salary, the request and the candidate's submission."""
    ok(mark_attendance(api, w, w.iv_a, "present"))
    ok(mark_attendance(api, w, w.iv_b, "absent"))
    ok(enter_scores(api, w, [score_row(w.a)]))
    ok(decide(api, w, w.iv_a, w.panel_a), 201)
    ok(forward_salary(api, w, w.iv_a), 201)
    ok(request_documents(api, w), 201)
    token = candidate_token(w.a)
    browser = candidate_browser(w.a, token)
    upload, value, submit = candidate_fills_documents(browser, token)
    assert upload.status_code == 201, upload.content
    assert value.status_code == 200, value.content
    assert submit.status_code == 200, submit.content
    return token, browser


def run_to_verified(api, w):
    token, browser = run_to_documents_submitted(api, w)
    for response in verify_all(api, w):
        ok(response)
    return token, browser


def run_to_released(api, w):
    token, browser = run_to_verified(api, w)
    pv = ok(preview(api, w), 201)
    rel = ok(release(api, w, pv["previewId"]), 201)
    return token, browser, pv, rel


# --- the happy path ---------------------------------------------------------------------------------


def test_the_interview_day_runs_to_a_hired_candidate_and_one_hiring_record(
    world, api, on_commit, fake_soffice
):
    w = world

    # attendance: Asha is present, Vikram absent (H07: an absent candidate stays in Interview)
    ok(mark_attendance(api, w, w.iv_a, "present"))
    ok(mark_attendance(api, w, w.iv_b, "absent"))
    w.b.refresh_from_db()
    assert w.b.stage == "interview"

    # scores: one decimal; a row for Asha only (Vikram did not attend)
    grid = ok(enter_scores(api, w, [score_row(w.a)]))
    assert grid["succeeded"] == 1
    assert AssessmentResult.objects.get(application=w.a).marks == 32.5

    # the panel: Asha qualified, both panel members present (H12: panel present includes the decider)
    ok(decide(api, w, w.iv_a, w.panel_a), 201)
    assert InterviewDecision.objects.filter(interview=w.iv_a).count() == 1

    # the salary is forwarded by panel member A (H14); the response carries no figure
    forwarded = ok(forward_salary(api, w, w.iv_a), 201)
    assert set(forwarded) == {"forwardedAt", "forwardedBy"}
    assert str(AMOUNT) not in str(forwarded)

    # documents: the request moves Asha to Documents; the candidate uploads, fills and submits
    ok(request_documents(api, w), 201)
    w.a.refresh_from_db()
    assert w.a.stage == "documents"
    token = candidate_token(w.a)
    browser = candidate_browser(w.a, token)
    upload, value, submit = candidate_fills_documents(browser, token)
    assert upload.status_code == 201, upload.content
    assert value.status_code == 200, value.content
    assert submit.status_code == 200, submit.content
    for response in verify_all(api, w):
        ok(response)
    assert DocumentRequest.objects.get(application=w.a).state == "verified"

    # offer: preview (no reference number used), then release (reference, stage, one email)
    pv = ok(preview(api, w), 201)
    assert pv["warnings"] == []
    rel = ok(release(api, w, pv["previewId"]), 201)
    letter = OfferLetter.objects.get(application=w.a)
    fy = financial_year(ist_today())
    assert re.match(REFERENCE_RE.format(fy=re.escape(fy)), letter.reference_no), letter.reference_no
    assert rel["letter"]["referenceNo"] == letter.reference_no
    assert letter.state == "released"
    w.a.refresh_from_db()
    assert w.a.stage == "offer"
    message = OutboundMessage.objects.get(application_id=w.a.pk, email_type="offer_letter")
    assert [a["document_id"] for a in message.attachments] == [str(letter.pdf_id)]
    assert "/status/" in message.body_html
    assert letter.reference_no in message.body_html

    # the candidate reads the offer and accepts with the typed name (I06)
    ok(browser.get(f"{candidate_public(token)}/offer"))
    pdf = browser.get(f"{candidate_public(token)}/offer/pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    with on_commit():
        ok(candidate_accepts(browser, token, NAME_A))
    w.a.refresh_from_db()
    assert w.a.stage == "hired"
    letter.refresh_from_db()
    assert letter.state == "accepted" and letter.accepted_name == NAME_A
    assert_event("offers.letter.accepted", count=1)

    # the hiring record: generated once (AS-19); a second run changes nothing
    generate_hiring_record(application_id=str(w.a.pk))
    again = generate_hiring_record(application_id=str(w.a.pk))
    assert HiringRecord.objects.filter(application=w.a).count() == 1
    assert not again.get("generated", 0)
    record = api(w.hr).get(f"{base(w.company)}/applications/{w.a.pk}/hiring-record.pdf")
    assert record.status_code == 200 and record["Content-Type"] == "application/pdf"
    assert (
        api(w.hm).get(f"{base(w.company)}/applications/{w.a.pk}/hiring-record.pdf").status_code
        == 403
    )

    # openings: one opening, filled once: each recipient gets exactly one job.openings_filled
    w.job.refresh_from_db()
    assert w.job.hired_count == w.job.openings == 1
    counts = (
        Notification.objects.filter(company=w.company, type="job.openings_filled")
        .values("user_id")
        .annotate(n=Count("id"))
    )
    assert counts.exists()
    assert all(row["n"] == 1 for row in counts), list(counts)
    assert Notification.objects.filter(user=w.hm, type="job.openings_filled").count() == 1

    # a second accept of the same letter is refused: the offer is no longer open
    second = candidate_accepts(browser, token, NAME_A)
    assert_problem(second, 409, "OFFER_NOT_OPEN")
    assert HiringRecord.objects.filter(application=w.a).count() == 1


# --- negative paths ---------------------------------------------------------------------------------


def test_release_is_refused_until_documents_are_verified(world, api, fake_soffice):
    w = world
    run_to_documents_submitted(api, w)
    assert_problem(preview(api, w), 409, "DOCUMENTS_NOT_VERIFIED")
    assert not OfferPreview.objects.exists()
    assert not OfferLetter.objects.exists()

    for response in verify_all(api, w):
        ok(response)
    pv = ok(preview(api, w), 201)
    # the documents are reopened after the preview: the release is refused and no letter exists
    DocumentRequest.objects.filter(application=w.a).update(state="submitted", verified_at=None)
    assert_problem(release(api, w, pv["previewId"]), 409, "DOCUMENTS_NOT_VERIFIED")
    assert not OfferLetter.objects.exists()
    w.a.refresh_from_db()
    assert w.a.stage == "documents"


def test_a_decision_change_after_documents_are_requested_is_locked(world, api):
    """H11: the decision is frozen once documents were requested (U25 decision rules)."""
    w = world
    ok(mark_attendance(api, w, w.iv_a, "present"))
    ok(decide(api, w, w.iv_a, w.panel_a), 201)
    ok(request_documents(api, w), 201)
    change = decide(
        api, w, w.iv_a, w.panel_a, decision="not_qualified", score=4.0, changeReason="Rethink"
    )
    assert_problem(change, 409, "DECISION_LOCKED")
    assert InterviewDecision.objects.filter(interview=w.iv_a).count() == 1
    assert InterviewDecision.objects.filter(interview=w.iv_a, decision="qualified").exists()


def test_a_template_that_slipped_past_its_check_is_refused_when_filled(world, api, fake_soffice):
    """I04: a letter that states pay is refused at fill time, with the offending line."""
    w = world
    slipped = make_letter_template(
        w.company,
        lines=[*LETTER, "Your CTC is 6 lakh per annum."],
        passed=True,
        name="Slipped",
    )
    JobOfferTemplate.objects.filter(job_post=w.job).update(template=slipped)
    run_to_verified(api, w)
    body = assert_problem(preview(api, w), 400, "SALARY_WORDS_FOUND")
    assert any("CTC" in line for line in body["fieldErrors"]["lines"]), body
    assert not OfferPreview.objects.exists()
    assert fake_soffice == []  # refused before any conversion runs


def test_a_withdrawn_offer_returns_to_documents_and_cannot_be_accepted(world, api, fake_soffice):
    w = world
    token, browser, pv, rel = run_to_released(api, w)
    letter_id = rel["letter"]["id"]
    ok(withdraw(api, w, letter_id), 200)
    w.a.refresh_from_db()
    assert w.a.stage == "documents"  # I07
    letter = OfferLetter.objects.get(pk=letter_id)
    assert letter.state == "withdrawn"
    assert_problem(candidate_accepts(browser, token, NAME_A), 409, "OFFER_NOT_OPEN")
    assert not Event.objects.filter(event_type="offers.letter.accepted").exists()


def test_the_scores_take_one_decimal_within_bounds_and_corrections_keep_history(world, api):
    w = world
    ok(mark_attendance(api, w, w.iv_a, "present"))
    url = f"{base(w.company)}/applications/{w.a.pk}/assessment-result"
    assert_problem(
        api(w.hm).post(url, {"attended": True, "marks": 51, "setLabel": "Set A"}, format="json"),
        400,
        "VALIDATION_ERROR",
    )
    assert_problem(
        api(w.hm).post(url, {"attended": True, "marks": 32.55, "setLabel": "Set A"}, format="json"),
        400,
        "VALIDATION_ERROR",
    )
    ok(enter_scores(api, w, [score_row(w.a)]))
    bad = enter_scores(api, w, [score_row(w.a, marks=35)]).json()
    assert bad["results"][0]["code"] == "VALIDATION_ERROR"
    assert "correctionReason" in bad["results"][0]["fieldErrors"]
    corrected = enter_scores(
        api,
        w,
        [score_row(w.a, marks=35, correctionReason="Re-checked the sheet", expectedRevision=1)],
    ).json()
    assert corrected["succeeded"] == 1
    rows = AssessmentResult.objects.filter(application=w.a).order_by("created_at")
    assert rows.count() == 2
    assert rows.last().marks == 35 and rows.first().marks == 32.5
    assert rows.last().supersedes_id == rows.first().pk


# --- printing on the interview day ------------------------------------------------------------------


def test_the_day_prints_in_slot_order_with_every_print_logged(world, api):
    w = world
    attach_resume(w.a, 2)
    attach_resume(w.b, 1)

    sheets = ok(api(w.hr).get(f"{base(w.company)}/interview-batches/{w.batch.pk}/print-sheets"))
    assert [s["applicationId"] for s in sheets["sheets"]] == [str(w.a.pk), str(w.b.pk)]
    assert sheets["printedBy"] == w.hr.full_name
    assert Event.objects.filter(event_type="printing.sheet.printed").count() == 2

    resp = api(w.hr).get(f"{base(w.company)}/interview-batches/{w.batch.pk}/resumes.pdf")
    assert resp.status_code == 200 and resp["Content-Type"] == "application/pdf"
    assert resp["X-Resumes-Merged"] == "2" and resp["X-Resumes-Skipped"] == "0"
    pages = pdf_text(resp.content)
    assert len(pages) == 2 + 1, "the page count is the sum of the resumes in slot order"
    printed = Event.objects.filter(event_type="document.printed")
    assert printed.count() == 2
    assert {e.payload["batch_id"] for e in printed} == {str(w.batch.pk)}


# --- real LibreOffice ---------------------------------------------------------------------------------


@pytest.mark.libreoffice
def test_release_with_real_libreoffice_writes_the_letter_with_the_reference(
    company, api, settings, monkeypatch
):
    """The one C1 path that needs the converter for real: the released letter is a valid PDF that
    carries its reference number and the candidate's name, with no placeholders left."""
    import os

    from core import storage
    from core.pdf import pdf_text

    path = getattr(settings, "SOFFICE_PATH", "") or ""
    if not os.path.isfile(path):
        pytest.skip("SOFFICE_PATH is not set to an existing file")
    w = build_world(company)  # no fake converter: the real one runs inside the release
    # the same generous timeout the U27 real-conversion test uses: a loaded machine can exceed the default
    from apps.offers import letters
    from core.pdf import convert

    real = convert.docx_to_pdf
    monkeypatch.setattr(letters, "docx_to_pdf", lambda data, **kw: real(data, timeout=400))
    run_to_verified(api, w)
    pv = ok(preview(api, w), 201)
    ok(release(api, w, pv["previewId"]), 201)
    letter = OfferLetter.objects.get(application=w.a)
    data = storage.read_bytes(letter.pdf)
    assert storage.is_valid_pdf(data)
    text = " ".join(pdf_text(data))
    assert letter.reference_no in text
    assert NAME_A in text
    assert "{{" not in text
