"""Regression tests for the U14 security re-check (C6) on the offer side: pay wording in document
properties (template upload and filled letter) and Latin small capitals."""

import pytest

from apps.offers import services
from apps.offers.salary_words import find_salary_lines, fold, salary_terms
from apps.offers.tests.test_templates_api import CLEAN, docx, upload
from core.errors import ValidationFailed
from core.pdf import docx_text, render_docx
from core.pdf.tests import helpers as h
from core.pdf.tests.test_recheck_c6 import (
    with_core,
    with_custom_property,
    with_extended_property,
)
from core.testing.asserts import assert_problem

pytestmark = pytest.mark.django_db

PAY = "CTC 12 LPA"
VALUES = {
    "candidate_name": "A",
    "designation": PAY,
    "department": "D",
    "location": "L",
    "joining_date": "01-01-2027",
    "accept_by": "05-01-2027",
}


# --- 3. small capitals --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "ꜱᴀʟᴀʀʏ",
        "ᴄᴛᴄ",
        "ᴄᴛᴄ 12",
        "ʟᴘᴀ",
        "ʀᴇᴍᴜɴᴇʀᴀᴛɪᴏɴ",
        "ꜱᴛɪᴘᴇɴᴅ",
        "ᴄᴏᴍᴘᴇɴꜱᴀᴛɪᴏɴ",
        "ɢʀᴏꜱꜱ",
        "ʙᴀꜱɪᴄ ᴘᴀʏ",
        "ᴛᴀᴋᴇ ʜᴏᴍᴇ",
        "ʀᴜᴘᴇᴇꜱ",
        "ᴀʟʟᴏᴡᴀɴᴄᴇ",
        "ᴘᴇʀ ᴀɴɴᴜᴍ",
        "ʟᴀᴋʜ",
        "Sᴀʟᴀʀʏ",
    ],
)
def test_latin_small_capitals_do_not_hide_pay_wording(text):
    assert salary_terms(text), ascii(text)
    assert find_salary_lines(["Fine", text]) != []


def test_every_small_capital_is_mapped_to_its_latin_letter():
    pairs = "ᴀa ʙb ᴄc ᴅd ᴇe ꜰf ɢg ʜh ɪi ᴊj ᴋk ʟl ᴍm ɴn ᴏo ᴘp ʀr ꜱs ᴛt ᴜu ᴠv ᴡw ʏy ᴢz".split()
    assert len(pairs) == 24
    for pair in pairs:
        assert fold(pair[0]) == pair[1], ascii(pair)


def test_small_capitals_in_ordinary_words_are_not_a_problem():
    assert salary_terms("ᴡᴇʟᴄᴏᴍᴇ ᴛᴏ ᴛʜᴇ ᴛᴇᴀᴍ") == []


# --- 1. properties in the salary check ------------------------------------------------------------


@pytest.mark.parametrize(
    "prop", ["title", "subject", "author", "keywords", "comments", "category", "last_modified_by"]
)
def test_pay_wording_in_a_core_property_is_found(prop):
    data = with_core(docx(), **{prop: PAY})
    assert find_salary_lines(docx_text(data)) == [PAY]


def test_pay_wording_in_custom_and_extended_properties_is_found():
    assert find_salary_lines(docx_text(with_custom_property(docx(), PAY))) == [PAY]
    assert find_salary_lines(docx_text(with_extended_property(docx(), PAY))) == [PAY]


def test_a_clean_package_has_no_salary_looking_text_in_its_properties():
    assert find_salary_lines(docx_text(docx())) == []
    assert find_salary_lines(docx_text(with_core(docx(), title="Offer letter"))) == []


@pytest.mark.parametrize("instruction", [" TITLE ", " SUBJECT ", ' DOCPROPERTY "Pay" '])
def test_title_field_with_pay_in_the_title_is_refused_at_upload(api, hr_admin, instruction):
    data = h.with_field(with_core(docx(), title=PAY), instruction)
    resp = upload(api, hr_admin, data, name="Property test")
    assert_problem(resp, 400, "DOCX_UNSAFE")


def test_pay_in_a_property_without_a_field_is_refused_at_upload_with_its_line(api, hr_admin):
    resp = upload(api, hr_admin, with_core(docx(), title=PAY), name="Property test")
    body = assert_problem(resp, 400, "SALARY_WORDS_FOUND")
    assert body["fieldErrors"]["lines"] == [PAY]
    resp = upload(api, hr_admin, with_custom_property(docx(), PAY), name="Property test 2")
    assert_problem(resp, 400, "SALARY_WORDS_FOUND")


def test_a_clean_property_is_accepted_at_upload(api, hr_admin):
    resp = upload(api, hr_admin, with_core(docx(), title="Offer letter"), name="Property ok")
    assert resp.status_code == 201, resp.content


def test_a_filled_letter_whose_property_carries_pay_is_refused():
    # docxtpl fills merge fields in core properties, so a value can bring pay wording into one
    template = with_core(docx(CLEAN), title="{{ designation }}")
    names = set(VALUES)
    filled = render_docx(template, VALUES, allowed_fields=names)
    with pytest.raises(ValidationFailed) as err:
        services.check_filled_letter(filled)
    assert err.value.code == "SALARY_WORDS_FOUND"
    assert PAY in err.value.field_errors["lines"]
    clean = render_docx(template, {**VALUES, "designation": "Associate"}, allowed_fields=names)
    services.check_filled_letter(clean)


def test_a_template_with_a_title_field_cannot_be_filled():
    template = h.with_field(with_core(docx(CLEAN), title="{{ designation }}"), " TITLE ")
    with pytest.raises(ValidationFailed) as err:
        render_docx(template, VALUES, allowed_fields=set(VALUES))
    assert err.value.code == "DOCX_UNSAFE"


def test_check_filled_letter_refuses_a_letter_with_a_stored_pay_property():
    with pytest.raises(ValidationFailed) as err:
        services.check_filled_letter(with_core(docx(CLEAN), subject="Gross 5 LPA"))
    assert err.value.code == "SALARY_WORDS_FOUND"
