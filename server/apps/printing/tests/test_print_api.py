"""Print data and logging: sheet JSON, batch order, merged resumes with the H15 footer (U26 C2)."""

from __future__ import annotations

import datetime as dt
import io
import re
from decimal import Decimal

import pytest
from django.utils import timezone
from pypdf import PdfReader, PdfWriter

from apps.applications.factories import ApplicationFactory
from apps.applications.models import Answer
from apps.assessments.factories import (
    AssessmentFactory,
    AssessmentFileFactory,
    AssessmentResultFactory,
    make_document,
)
from apps.forms.factories import application_schema, compensation_question, ensure_form_version
from apps.forms.models import FormVersion
from apps.interviews.factories import InterviewBatchFactory, InterviewFactory
from apps.interviews.models import Interview
from apps.jobs.factories import build_scoping_world
from core.models import Event
from core.pdf import pdf_text
from core.testing.asserts import assert_other_company_denied, assert_problem

pytestmark = pytest.mark.django_db

SALARY = "Rs 9,50,000 per annum"
ANSWER_KEY_NAME = "SECRET-KEY-FILE"


def pdf_bytes(pages: int, label: str) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=595, height=842)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def add_answers(app, *, resume_pages: int | None):
    candidate = app.candidate
    values = [
        ("qfullname", candidate.full_name),
        ("qemail", candidate.email),
        ("qphone", candidate.phone),
        ("qnotice", "30 days"),
    ]
    for qid, value in values:
        row = Answer(application=app, question_id=qid)
        row.set_value(value, sensitive=False)
        row.save()
    comp = Answer(application=app, question_id="qexpectedctc")
    comp.set_value(SALARY, sensitive=True)
    comp.save()
    if resume_pages is not None:
        doc = make_document(
            app.company,
            owner_type="application.resume",
            name="cv.pdf",
            data=pdf_bytes(resume_pages, app.number),
        )
        doc.owner_id = app.pk
        doc.save()
        row = Answer(application=app, question_id="qresume")
        row.set_value(
            [{"documentId": str(doc.pk), "filename": "cv.pdf", "sizeBytes": doc.size_bytes}],
            sensitive=False,
        )
        row.save()


@pytest.fixture
def w(company):
    world = build_scoping_world(company)
    notice = {"id": "qnotice", "type": "short_text", "label": "Notice period", "pii": "none"}
    schema = application_schema([notice, compensation_question()])
    first = ensure_form_version(world.j1)
    world.form_version = FormVersion.objects.create(
        form=first.form, version_no=first.version_no + 1, schema=schema, used=True
    )
    return world


@pytest.fixture
def day(w):
    """j1 with a test set (max 50) and a day of three candidates; resumes of 1, 2 and 3 pages
    (the middle one has no resume at all in ``gap_day``)."""
    v1 = AssessmentFactory(job_post=w.j1, max_marks=Decimal("50.0"), pass_marks=Decimal("20.0"))
    AssessmentFileFactory(assessment=v1, label="Set A")
    AssessmentFileFactory(assessment=v1, kind="answer_key", label=ANSWER_KEY_NAME)
    batch = InterviewBatchFactory(job_post=w.j1)
    base = timezone.now() + dt.timedelta(days=5)
    apps = []
    # created in reverse so that slot order differs from creation order
    for index, pages in ((2, 3), (1, 2), (0, 1)):
        app = ApplicationFactory(
            form_version=w.form_version,
            job_post=w.j1,
            stage="interview",
            candidate__full_name=f"Cand {index}",
        )
        InterviewFactory(
            application=app, batch=batch, starts_at=base + dt.timedelta(minutes=30 * index)
        )
        add_answers(app, resume_pages=pages)
        apps.append((index, app))
    apps = [a for _i, a in sorted(apps, key=lambda p: p[0])]
    AssessmentResultFactory(application=apps[0], assessment=v1, marks=Decimal("41.5"))
    return type("Day", (), {"v1": v1, "batch": batch, "apps": apps})


def sheet_url(c, app):
    return f"/api/v1/c/{c.slug}/applications/{app.pk}/print-sheet"


def sheets_url(c, batch):
    return f"/api/v1/c/{c.slug}/interview-batches/{batch.pk}/print-sheets"


def pdf_url(c, batch):
    return f"/api/v1/c/{c.slug}/interview-batches/{batch.pk}/resumes.pdf"


def lines_of(sheet):
    return [line for s in sheet["sections"] for i in s["items"] for line in i["lines"]]


# --- the sheet ----------------------------------------------------------------------------------


def test_sheet_has_the_header_slot_summary_score_and_answers(api, w, day):
    app = day.apps[0]
    resp = api(w.hr).get(sheet_url(w.company, app))
    assert resp.status_code == 200, resp.content
    sheet = resp.json()
    assert sheet["company"]["name"] == w.company.name
    assert sheet["job"]["title"] == w.j1.title and sheet["round"]["name"] == "Interview"
    assert sheet["slot"]["startsAt"].endswith("Z") and sheet["slot"]["venue"]
    assert sheet["summary"]["candidateName"] == "Cand 0"
    assert sheet["testScore"]["maxMarks"] == 50.0
    assert sheet["testScore"]["result"]["marks"] == 41.5
    assert sheet["printedBy"] == w.hr.full_name and sheet["printedAt"].endswith("Z")
    titles = [s["title"] for s in sheet["sections"]]
    assert "More about you" in titles
    assert "30 days" in lines_of(sheet)
    assert "cv.pdf" in lines_of(sheet)  # the file name, never its id
    assert str(app.pk) in sheet["applicationId"]
    assert "documentId" not in str(sheet)


def test_contact_is_masked_without_the_key_and_clear_with_it(api, w, day):
    app = day.apps[0]
    clear = api(w.hr).get(sheet_url(w.company, app)).json()
    assert clear["summary"]["email"] == app.candidate.email
    assert clear["summary"]["contactMasked"] is False
    assert app.candidate.email in lines_of(clear)
    masked = api(w.hm).get(sheet_url(w.company, app)).json()
    assert masked["summary"]["contactMasked"] is True
    assert app.candidate.email not in str(masked)
    assert app.candidate.phone not in str(masked)


def test_compensation_only_for_the_key_holder_and_unmasking_is_logged(api, w, day):
    app = day.apps[0]
    for user in (w.hm, w.rec):
        assert SALARY not in str(api(user).get(sheet_url(w.company, app)).json())
        assert "Expected CTC" not in str(api(user).get(sheet_url(w.company, app)).json())
    assert not Event.objects.filter(event_type="pii.compensation_unmasked").exists()
    sheet = api(w.hr).get(sheet_url(w.company, app)).json()
    assert SALARY in lines_of(sheet)
    event = Event.objects.get(event_type="pii.compensation_unmasked")
    assert event.subject_id == app.pk and SALARY not in str(event.payload)


def test_the_answer_key_and_negotiated_salary_never_appear(api, w, day):
    for user in (w.hr, w.hm, w.rec):
        text = str(api(user).get(sheet_url(w.company, day.apps[0])).json())
        assert ANSWER_KEY_NAME not in text and "answerKey" not in text
        assert "negotiated" not in text.lower()
    text = str(api(w.hr).get(sheets_url(w.company, day.batch)).json())
    assert ANSWER_KEY_NAME not in text and "answerKey" not in text


def test_a_panel_member_of_the_job_prints_its_candidates_with_the_score(api, w, day):
    panelist = w.j1.panel.first()
    sheet = api(panelist).get(sheet_url(w.company, day.apps[0])).json()
    assert sheet["testScore"]["result"]["marks"] == 41.5
    assert sheet["summary"]["contactMasked"] is True


def test_sheet_without_a_score_or_test_set(api, w, day):
    plain = day.apps[1]
    sheet = api(w.hr).get(sheet_url(w.company, plain)).json()
    assert sheet["testScore"]["result"] is None and sheet["testScore"]["maxMarks"] == 50.0
    other = ApplicationFactory(job_post=w.j2)
    assert api(w.hr).get(sheet_url(w.company, other)).json()["testScore"] is None


def test_an_event_per_sheet_with_the_subject(api, w, day):
    app = day.apps[0]
    api(w.hr).get(sheet_url(w.company, app))
    api(w.hr).get(sheet_url(w.company, app))
    events = Event.objects.filter(event_type="printing.sheet.printed", subject_id=app.pk)
    assert events.count() == 2  # every call is a print
    assert events.first().payload["scope"] == "single"


# --- permissions ----------------------------------------------------------------------------------


def test_permission_matrix_single_sheet(api, w, day):
    app = day.apps[0]
    for user in (w.hr, w.rec, w.hm):
        assert api(user).get(sheet_url(w.company, app)).status_code == 200
    assert_problem(api(w.nobody).get(sheet_url(w.company, app)), 404, "NOT_FOUND")
    # a hiring manager of another department cannot see j1's applicants
    assert_problem(api(w.panel_user).get(sheet_url(w.company, app)), 404, "NOT_FOUND")


def test_a_panel_member_prints_only_candidates_with_a_live_interview_on_their_job(api, w):
    assert api(w.panel_user).get(sheet_url(w.company, w.ap_live)).status_code == 200
    assert_problem(api(w.panel_user).get(sheet_url(w.company, w.ap_none)), 404, "NOT_FOUND")
    assert_problem(api(w.panel_user).get(sheet_url(w.company, w.ap_cancelled)), 404, "NOT_FOUND")


def test_other_company_is_denied(api, w, day, outsider):
    assert_other_company_denied(api(outsider), "get", sheet_url(w.company, day.apps[0]))
    assert_other_company_denied(api(outsider), "get", sheets_url(w.company, day.batch))
    assert_other_company_denied(api(outsider), "get", pdf_url(w.company, day.batch))


def test_anonymous_is_401(anon_api, w, day):
    for path in (
        sheet_url(w.company, day.apps[0]),
        sheets_url(w.company, day.batch),
        pdf_url(w.company, day.batch),
    ):
        assert anon_api.get(path).status_code == 401


# --- the batch -------------------------------------------------------------------------------------


def test_batch_sheets_are_in_slot_order_and_each_is_logged(api, w, day):
    resp = api(w.hr).get(sheets_url(w.company, day.batch))
    assert resp.status_code == 200
    body = resp.json()
    assert [s["applicationId"] for s in body["sheets"]] == [str(a.pk) for a in day.apps]
    assert [s["summary"]["candidateName"] for s in body["sheets"]] == ["Cand 0", "Cand 1", "Cand 2"]
    assert Event.objects.filter(event_type="printing.sheet.printed").count() == 3
    assert body["printedBy"] == w.hr.full_name


def test_batch_skips_cancelled_interviews(api, w, day):
    Interview.objects.filter(application=day.apps[1]).update(state="cancelled")
    body = api(w.hr).get(sheets_url(w.company, day.batch)).json()
    assert len(body["sheets"]) == 2


def test_batch_permissions(api, w, day):
    for user in (w.hr, w.rec, w.hm):
        assert api(user).get(sheets_url(w.company, day.batch)).status_code == 200
        assert api(user).get(pdf_url(w.company, day.batch)).status_code == 200
    assert_problem(api(w.nobody).get(sheets_url(w.company, day.batch)), 404, "NOT_FOUND")
    assert_problem(api(w.panel_user).get(sheets_url(w.company, day.batch)), 404, "NOT_FOUND")
    other = InterviewBatchFactory(job_post=w.j2)
    assert_problem(api(w.hm).get(sheets_url(w.company, other)), 404, "NOT_FOUND")


def test_the_panel_prints_the_day_of_their_own_job(api, w):
    batch = InterviewBatchFactory(job_post=w.jp)
    Interview.objects.filter(application=w.ap_live).update(batch=batch)
    body = api(w.panel_user).get(sheets_url(w.company, batch)).json()
    assert [s["applicationId"] for s in body["sheets"]] == [str(w.ap_live.pk)]


# --- resumes.pdf -----------------------------------------------------------------------------------


def test_merged_resumes_follow_slot_order_sum_the_pages_and_carry_the_footer(api, w, day):
    resp = api(w.hr).get(pdf_url(w.company, day.batch))
    assert resp.status_code == 200 and resp["Content-Type"] == "application/pdf"
    assert resp["Cache-Control"] == "private, no-store"
    assert resp["X-Resumes-Merged"] == "3" and resp["X-Resumes-Skipped"] == "0"
    data = resp.content
    reader = PdfReader(io.BytesIO(data))
    assert len(reader.pages) == 1 + 2 + 3  # slot order: 1-page, 2-page, 3-page resume
    pages = pdf_text(data)
    pattern = re.compile(
        rf"Printed by {re.escape(w.hr.full_name)} on \d{{2}}-\d{{2}}-\d{{4}} \d{{2}}:\d{{2}} (AM|PM)"
        r" · Confidential"
    )
    assert len(pages) == 6 and all(pattern.search(p) for p in pages), pages
    events = Event.objects.filter(event_type="document.printed")
    assert events.count() == 3
    assert {e.payload["batch_id"] for e in events} == {str(day.batch.pk)}


def test_resumes_without_a_pdf_are_skipped_and_counted(api, w, day):
    Answer.objects.filter(application=day.apps[1], question_id="qresume").delete()
    resp = api(w.hr).get(pdf_url(w.company, day.batch))
    assert resp.status_code == 200
    assert resp["X-Resumes-Merged"] == "2" and resp["X-Resumes-Skipped"] == "1"
    assert len(PdfReader(io.BytesIO(resp.content)).pages) == 1 + 3


def test_a_resume_pointing_at_another_candidates_document_is_not_printed(api, w, day):
    # a forged document id on one application must not pull in a file owned by another
    mine, theirs = day.apps[0], day.apps[1]
    theirs_value = Answer.objects.get(application=theirs, question_id="qresume").value
    row = Answer.objects.get(application=mine, question_id="qresume")
    row.value = theirs_value
    row.save()
    resp = api(w.hr).get(pdf_url(w.company, day.batch))
    assert resp["X-Resumes-Merged"] == "2" and resp["X-Resumes-Skipped"] == "1"


def test_no_resumes_at_all_is_a_conflict(api, w, day):
    Answer.objects.filter(question_id="qresume").delete()
    assert_problem(api(w.hr).get(pdf_url(w.company, day.batch)), 409, "STATE_NOT_ALLOWED")


def test_no_public_route_and_no_marks_in_the_sheet_urls(w):
    from importlib import import_module

    urls = import_module("apps.printing.urls")
    assert urls.public_urlpatterns == [] and urls.global_urlpatterns == []


# --- review fixes (C4): preflight, caps, throttle, untrusted PDF actions, event payloads ----------


def _swap_resume(app, data: bytes):
    """Replace the stored resume of ``app`` with ``data`` (same document row, new blob)."""
    doc = make_document(app.company, owner_type="application.resume", name="cv.pdf", data=data)
    doc.owner_id = app.pk
    doc.save()
    row = Answer.objects.get(application=app, question_id="qresume")
    row.set_value(
        [{"documentId": str(doc.pk), "filename": "cv.pdf", "sizeBytes": doc.size_bytes}],
        sensitive=False,
    )
    row.save()
    return doc


def _encrypted_pdf() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    writer.encrypt("secret")
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def _hostile_pdf() -> bytes:
    from pypdf.generic import DictionaryObject, NameObject, TextStringObject

    writer = PdfWriter()
    page = writer.add_blank_page(width=595, height=842)
    js = DictionaryObject(
        {
            NameObject("/S"): NameObject("/JavaScript"),
            NameObject("/JS"): TextStringObject("app.alert('x')"),
        }
    )
    writer._root_object[NameObject("/OpenAction")] = js
    page[NameObject("/AA")] = DictionaryObject({NameObject("/O"): js})
    link = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Annot"),
            NameObject("/Subtype"): NameObject("/Link"),
            NameObject("/Rect"): writer._add_object(
                __import__("pypdf").generic.ArrayObject(
                    [__import__("pypdf").generic.NumberObject(n) for n in (0, 0, 50, 50)]
                )
            ),
            NameObject("/A"): DictionaryObject(
                {
                    NameObject("/S"): NameObject("/Launch"),
                    NameObject("/F"): TextStringObject("calc.exe"),
                }
            ),
        }
    )
    page[NameObject("/Annots")] = __import__("pypdf").generic.ArrayObject(
        [writer._add_object(link)]
    )
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def test_an_encrypted_resume_is_skipped_and_named_not_the_whole_day_failed(api, w, day):
    _swap_resume(day.apps[1], _encrypted_pdf())
    resp = api(w.hr).get(pdf_url(w.company, day.batch))
    assert resp.status_code == 200, resp.content
    assert resp["X-Resumes-Merged"] == "2" and resp["X-Resumes-Skipped"] == "1"
    assert resp["X-Resumes-Skipped-Numbers"] == day.apps[1].number
    assert len(PdfReader(io.BytesIO(resp.content)).pages) == 1 + 3


def test_a_broken_resume_is_skipped(api, w, day):
    _swap_resume(day.apps[2], b"%PDF-1.4 this is not really a pdf")
    resp = api(w.hr).get(pdf_url(w.company, day.batch))
    assert resp.status_code == 200
    assert resp["X-Resumes-Merged"] == "2" and resp["X-Resumes-Skipped"] == "1"


def test_an_oversized_resume_is_skipped(api, w, day):
    from apps.printing import services

    _swap_resume(day.apps[0], pdf_bytes(services.RESUME_MAX_PAGES + 1, "long"))
    resp = api(w.hr).get(pdf_url(w.company, day.batch))
    assert resp.status_code == 200
    assert resp["X-Resumes-Merged"] == "2" and resp["X-Resumes-Skipped"] == "1"
    assert len(PdfReader(io.BytesIO(resp.content)).pages) == 2 + 3


def test_a_resume_over_the_byte_limit_is_skipped_without_reading_it(api, w, day, monkeypatch):
    from apps.printing import services

    monkeypatch.setattr(services, "RESUME_MAX_BYTES", 10)
    resp = api(w.hr).get(pdf_url(w.company, day.batch))
    assert_problem(resp, 409, "STATE_NOT_ALLOWED")  # every file is over 10 bytes: nothing to merge


def test_a_day_past_the_page_cap_is_a_409_with_a_clear_message(api, w, day, monkeypatch):
    from apps.printing import services

    monkeypatch.setattr(services, "DAY_MAX_PAGES", 5)  # the day has 1 + 2 + 3 pages
    body = assert_problem(api(w.hr).get(pdf_url(w.company, day.batch)), 409, "RESUMES_TOO_LARGE")
    assert "too large" in body["detail"]
    assert not Event.objects.filter(event_type="document.printed").exists()


def test_a_day_past_the_byte_cap_is_a_409(api, w, day, monkeypatch):
    from apps.printing import services

    monkeypatch.setattr(services, "DAY_MAX_BYTES", 100)
    assert_problem(api(w.hr).get(pdf_url(w.company, day.batch)), 409, "RESUMES_TOO_LARGE")


def test_the_merged_pdf_is_throttled_per_user(api, w, day):
    import time_machine

    with time_machine.travel(dt.datetime(2026, 12, 1, 10, 0, 5, tzinfo=dt.UTC), tick=False):
        client = api(w.hr)
        for _ in range(6):
            assert client.get(pdf_url(w.company, day.batch)).status_code == 200
        assert_problem(client.get(pdf_url(w.company, day.batch)), 429, "RATE_LIMITED")


def test_a_pdf_with_open_action_and_page_actions_comes_out_clean(api, w, day):
    from core.pdf import merge_pdfs

    hostile = _hostile_pdf()
    assert b"/OpenAction" in hostile and b"/Launch" in hostile and b"/AA" in hostile
    clean = merge_pdfs([hostile], footer="Printed by X · Confidential")
    for needle in (b"/OpenAction", b"/JavaScript", b"/JS", b"/Launch", b"/AA", b"/Annots", b"/URI"):
        assert needle not in clean, needle
    root = PdfReader(io.BytesIO(clean)).trailer["/Root"]
    for key in ("/OpenAction", "/Names", "/AcroForm", "/AA"):
        assert key not in root
    assert len(PdfReader(io.BytesIO(clean)).pages) == 1
    # and the same through the endpoint
    _swap_resume(day.apps[0], hostile)
    resp = api(w.hr).get(pdf_url(w.company, day.batch))
    assert resp.status_code == 200
    assert b"/Launch" not in resp.content and b"/OpenAction" not in resp.content


def test_document_printed_carries_ids_and_kind_but_no_file_name(api, w, day):
    api(w.hr).get(pdf_url(w.company, day.batch))
    for event in Event.objects.filter(event_type="document.printed"):
        assert "filename" not in event.payload and "cv.pdf" not in str(event.payload)
        assert event.payload["kind"] == "application.resume" and event.payload["document_id"]
