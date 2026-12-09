"""C2 business-flow abuse (U31). Rows: WEB21-A04, WEB25-A06, API-6.

The flow controls are proven by the earlier suites and referenced as evidence:
* OTP send limits, the 60 s resend, five tries, honeypot and 8 s rule (G07), duplicate active
  application and the G01 re-apply rules: ``tests/integration/w3/test_c1_apply_flow.py``;
* blacklist refusal at OTP and submit (K03): ``tests/integration/w2/test_c3_otp_and_gates.py``,
  ``tests/integration/w3/test_c1_apply_flow.py``;
* self-approval refused (C14): ``tests/integration/w2/test_c2_job_lifecycle.py``;
* Idempotency-Key replay and 409 on a changed body: ``tests/integration/w1/test_idempotency.py``.
This module adds the stage-skip refusal and the salary-wording check on the offer letter (I04).
"""

from __future__ import annotations

import io

import pytest
from docx import Document as DocxDocument

from apps.offers.services import analyse, check_filled_letter
from core.errors import DomainError

pytestmark = pytest.mark.django_db


def _move(api, user, company, application_id, to_stage: str):
    url = f"/api/v1/c/{company.slug}/applications/{application_id}/move"
    return api(user).post(url, {"toStage": to_stage}, format="json")


def test_a04_a_stage_skip_is_refused_and_nothing_moves(api, recruiter, company, full_pipeline):
    """From ``applied`` straight to ``hired`` is a skip: refused, and the stage stays put."""
    p = full_pipeline("applied", company=company)
    resp = _move(api, recruiter, company, p.application.pk, "hired")
    assert resp.status_code in (400, 409, 422), resp.status_code
    p.application.refresh_from_db()
    assert p.application.stage == "applied"


def test_a04_a_stage_skip_by_the_hr_admin_is_refused_too(api, hr_admin, company, full_pipeline):
    """The gate is the machine, not the role: HR admin cannot skip either."""
    p = full_pipeline("screening", company=company)
    resp = _move(api, hr_admin, company, p.application.pk, "offer")
    assert resp.status_code in (400, 409, 422), resp.status_code
    p.application.refresh_from_db()
    assert p.application.stage == "screening"


def _docx(*lines: str) -> bytes:
    doc = DocxDocument()
    for line in lines:
        doc.add_paragraph(line)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def test_a06_a_clean_offer_letter_passes_the_salary_check():
    data = _docx("Dear {{ candidate_name }}, we are pleased to offer you the role of Auditor.")
    assert analyse(data).salary_lines == []
    check_filled_letter(data)  # must not raise


@pytest.mark.parametrize(
    "line",
    [
        "Your salary will be 12 LPA.",
        "CTC: Rs. 9,00,000 per annum",
        "Monthly pay Rs. 75,000",
        "Sаlary: 75,000",  # Cyrillic 'a' in the word (confusable)
    ],
)
def test_a06_pay_wording_is_refused_on_the_offer_letter(line):
    data = _docx(f"Dear {{{{ candidate_name }}}}, {line}")
    with pytest.raises(DomainError) as excinfo:
        check_filled_letter(data)
    assert excinfo.value.code == "SALARY_WORDS_FOUND"


def test_a06_salary_words_in_a_document_property_are_refused():
    """U14 re-check (M): a DOCPROPERTY/TITLE field must not print pay through document properties."""
    doc = DocxDocument()
    doc.add_paragraph("Offer letter")
    doc.core_properties.title = "Salary 12 LPA"
    out = io.BytesIO()
    doc.save(out)
    analysed = analyse(out.getvalue())
    assert analysed.salary_lines, "pay wording in document properties must be found"

