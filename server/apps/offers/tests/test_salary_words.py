"""The salary-word check (I04): every listed word, the currency forms, and what must pass."""

import pytest

from apps.offers.salary_words import find_salary_lines, normalise, salary_terms

pytestmark = pytest.mark.django_db  # the session fixtures need the test database

REFUSED = [
    # the plan's list
    "Your salary will be discussed.",
    "Salaries are reviewed yearly.",
    "SALARY",
    "Annual CTC applies.",
    "ctc",
    "C.T.C. details follow",
    "Compensation is agreed separately.",
    "Remuneration as agreed.",
    "A monthly stipend is paid.",
    "Stipends differ",
    "That is 6 LPA in total.",
    "L.P.A. basis",
    "Paid per annum.",
    "Paid per   annum",
    "Paid PER\tANNUM",
    "₹",
    "₹5,00,000",
    "Amount ₹ 50,000",
    "6₹",
    # Rs. / INR + number
    "Rs. 5,00,000",
    "Rs.5000",
    "Rs 5,00,000",
    "RS: 5000",
    "INR 50000",
    "INR50000",
    "inr - 5000",
    "Offer of INR 6,00,000 only",
    # the I04 additions
    "A house allowance applies.",
    "Allowances are extra.",
    "Gross pay is higher",
    "gross",
    "Your basic pay is fixed.",
    "Basic   Pay",
    "The take-home is lower.",
    "take home pay",
    "Takehome",
    "Take  -  home",
    "Six lakh a year",
    "5 Lakhs",
    # forms beyond the list (AS-130)
    "5 lacs",
    "Five rupees",
    "50,000 INR",
    "5000 Rs",
    "50,000/-",
    # disguise attempts
    "Sal​ary",
    "S­alary",
    "Ｓａｌａｒｙ",  # full-width Salary
    "ＣＴＣ",  # full-width CTC
]

ACCEPTED = [
    "Dear {{ candidate_name }},",
    "We are pleased to offer you the position of {{ designation }}.",
    "Please accept on or before {{ accept_by }}.",
    "Yours sincerely, Ms. Rao",
    "Dr. Alpa Lakhani and Mr. Grossman attended.",
    "Stipendiary magistrate",
    "Disallowance of the claim",
    "Reference VDTC/HR/OL/2026-27/0001",
    "Joining date 05-01-2027",
    "INR",  # the currency code without a number is not pay wording
    "Rs",
    "Our offices are in Mumbai.",
    "Ctcx and xctc are not words",
    "Please bring 2 photographs.",
    "",
]


@pytest.mark.parametrize("line", REFUSED)
def test_refused(line):
    assert salary_terms(line), line
    assert find_salary_lines(["Fine line", line, "Another fine line"]) == [normalise(line)]


@pytest.mark.parametrize("line", ACCEPTED)
def test_accepted(line):
    assert salary_terms(line) == [], line
    assert find_salary_lines([line]) == []


def test_each_matching_line_is_reported_once_and_in_order():
    lines = ["First salary line", "clean", "Rs. 5000", "First salary line", "per annum"]
    assert find_salary_lines(lines) == ["First salary line", "Rs. 5000", "per annum"]


def test_long_lines_are_trimmed():
    out = find_salary_lines(["salary " + "x" * 500])
    assert len(out[0]) == 300 and out[0].endswith("…")


def test_terms_are_reported_as_written():
    assert salary_terms("Your CTC is Rs. 5,00,000 per annum") == ["CTC", "Rs. 5", "per annum"]
