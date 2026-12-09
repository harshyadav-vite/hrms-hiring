"""The hiring record (U27 C4): made once on Hired, HR admin only."""

from __future__ import annotations

from decimal import Decimal

import pytest

from apps.interviews.models import NegotiatedSalary
from apps.offers import hiring_record
from apps.offers.models import HiringRecord, OfferLetter
from core import storage
from core.models import Event
from core.pdf import docx_text
from core.testing.asserts import assert_event, assert_other_company_denied, assert_problem

from .conftest import text_pdf

pytestmark = pytest.mark.django_db


@pytest.fixture
def h(company, full_pipeline, monkeypatch):
    """An application that was Hired through the real data model (letter accepted) but with no
    record yet; conversion is replaced by the fake that puts the docx text in the PDF."""
    p = full_pipeline("hired", company=company)
    HiringRecord.objects.filter(application=p.application).delete()
    seen = []

    def convert(data, **kwargs):
        seen.append(data)
        return text_pdf(docx_text(data))

    monkeypatch.setattr(hiring_record, "docx_to_pdf", convert)
    p.docs = seen
    return p


def add_salary(p, amount="650000", basis="per_annum", note="includes travel allowance"):
    return NegotiatedSalary.objects.create(
        application=p.application,
        interview=p.interview,
        amount_enc=amount,
        basis=basis,
        note_enc=note,
        forwarded_by=p.panel[0],
    )


def test_the_record_is_generated_once_with_every_section(h):
    add_salary(h)
    assert hiring_record.generate(h.application.pk) == {"generated": 1}
    record = HiringRecord.objects.get(application=h.application)
    assert storage.read_bytes(record.pdf).startswith(b"%PDF")
    assert (record.pdf.owner_type, record.pdf.owner_id) == (hiring_record.RECORD_OWNER, record.pk)
    text = "\n".join(docx_text(h.docs[0]))
    letter = OfferLetter.objects.get(application=h.application)
    for needle in (
        h.candidate.full_name,
        h.application.number,
        letter.reference_no,
        "Audit Associate",
        "35.0 out of 50.0",
        "Qualified, round 1, score 8.0",
        "₹ 6,50,000 per annum (includes travel allowance)",
    ):
        assert needle in text, needle
    assert text.count(": verified (") == 2  # both items of the verified request
    assert_event("offers.hiring_record.generated", count=1)
    # a second run (a retry, a double enqueue) changes nothing
    assert hiring_record.generate(h.application.pk) == {"generated": 0, "reason": "exists"}
    assert HiringRecord.objects.filter(application=h.application).count() == 1
    assert len(h.docs) == 1
    assert_event("offers.hiring_record.generated", count=1)


def test_the_latest_salary_entry_counts_and_none_is_stated(h):
    first = add_salary(h, amount="500000")
    NegotiatedSalary.objects.create(
        application=h.application,
        interview=h.interview,
        amount_enc="550000",
        basis="ctc_per_annum",
        forwarded_by=h.panel[0],
        correction_reason="Revised after the second talk",
        supersedes=first,
    )
    hiring_record.generate(h.application.pk)
    text = "\n".join(docx_text(h.docs[0]))
    assert "₹ 5,50,000 CTC per annum" in text and "5,00,000" not in text


def test_no_salary_forwarded_is_stated(h):
    hiring_record.generate(h.application.pk)
    assert "No salary was forwarded" in "\n".join(docx_text(h.docs[0]))


def test_the_salary_is_never_in_an_event(h):
    add_salary(h, amount="987654")
    hiring_record.generate(h.application.pk)
    assert not any("987654" in str(e.payload) for e in Event.objects.all())


def test_only_hired_applications_get_a_record(company, full_pipeline, monkeypatch):
    p = full_pipeline("offer", company=company)
    assert hiring_record.generate(p.application.pk) == {"generated": 0, "reason": "not_hired"}
    assert not HiringRecord.objects.exists()


def test_the_task_runs_the_generator(h):
    from apps.offers.tasks import generate_hiring_record

    assert generate_hiring_record.apply(kwargs={"application_id": str(h.application.pk)}).get() == {
        "generated": 1
    }


def test_the_built_docx_is_safe_for_the_converter(h):
    from core.pdf import check_docx_safe

    data = hiring_record.collect(h.application, OfferLetter.objects.get(application=h.application))
    check_docx_safe(hiring_record.build_docx(data))


# --- access ---------------------------------------------------------------------------------------


def url(p):
    return f"/api/v1/c/vdtc/applications/{p.application.pk}/hiring-record.pdf"


def test_the_hr_admin_reads_it_and_every_read_is_logged(api, h):
    add_salary(h)
    hiring_record.generate(h.application.pk)
    resp = api(h.hr).get(url(h))
    assert resp.status_code == 200 and resp["Content-Type"] == "application/pdf"
    assert resp["Cache-Control"].startswith("private")
    api(h.hr).get(url(h))
    assert_event("offers.hiring_record.viewed", count=2)
    record = HiringRecord.objects.get(application=h.application)
    view = api(h.hr).get(f"/api/v1/c/vdtc/documents/{record.pdf_id}/view")
    assert view.status_code == 200


def test_everyone_else_is_refused(api, h, recruiter, panel_user, outsider, tech_admin):
    hiring_record.generate(h.application.pk)
    record = HiringRecord.objects.get(application=h.application)
    for user in (h.hiring_manager, recruiter, panel_user):
        assert_problem(api(user).get(url(h)), 403, "FORBIDDEN")
        assert_problem(
            api(user).get(f"/api/v1/c/vdtc/documents/{record.pdf_id}/view"), 403, "FORBIDDEN"
        )
        assert_problem(
            api(user).get(f"/api/v1/c/vdtc/documents/{record.pdf_id}/download"), 403, "FORBIDDEN"
        )
    assert_other_company_denied(api(outsider), "get", url(h))
    assert api(tech_admin).get(url(h)).status_code == 200


def test_no_record_yet_is_a_404(api, h):
    assert_problem(api(h.hr).get(url(h)), 404, "NOT_FOUND")


def test_the_letters_list_tells_the_hr_admin_a_record_exists(api, h):
    hiring_record.generate(h.application.pk)
    body = api(h.hr).get(f"/api/v1/c/vdtc/applications/{h.application.pk}/offer-letters").json()
    assert body["hiringRecord"]["available"] is True
    assert Decimal("1") == 1
    manager = (
        api(h.hiring_manager)
        .get(f"/api/v1/c/vdtc/applications/{h.application.pk}/offer-letters")
        .json()
    )
    assert manager["hiringRecord"] is None


def test_every_read_of_the_salary_is_audited_without_the_amount(h):
    add_salary(h, amount="987654")
    hiring_record.generate(h.application.pk)
    events = Event.objects.filter(event_type="salary.read_for_hiring_record")
    assert events.count() == 1
    assert events.first().payload["found"] is True
    assert "987654" not in str(events.first().payload)


def test_the_read_is_audited_when_no_salary_was_forwarded_too(h):
    hiring_record.generate(h.application.pk)
    event = Event.objects.get(event_type="salary.read_for_hiring_record")
    assert event.payload["found"] is False
    hiring_record.generate(h.application.pk)  # runs twice: nothing is read the second time
    assert Event.objects.filter(event_type="salary.read_for_hiring_record").count() == 1
