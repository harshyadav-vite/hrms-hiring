"""Engine checks that are not vector cases: shared data stays in sync, purity, messages, edge input."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from apps.forms.engine import (
    ANSWER_CODES,
    SCHEMA_CODES,
    answer_message,
    clean_answers,
    default_application_schema,
    error_messages,
    knockout_flags,
    normalize_phone,
    validate_answers,
    validate_schema,
    visible_question_ids,
)
from apps.forms.engine.constants import ANSWER_CODES as CONST_ANSWER_CODES
from apps.forms.engine.messages import ANSWER_MESSAGES, SCHEMA_MESSAGES

ROOT = Path(__file__).resolve().parents[4]
SERVER = ROOT / "server"
VECTORS = ROOT / "shared" / "form-engine-vectors"
DECL = "I confirm the details are true."


def test_calling_codes_file_matches_phonenumbers():
    import phonenumbers

    shared = json.loads((VECTORS / "calling-codes.json").read_text(encoding="utf-8"))["codes"]
    assert sorted(shared) == sorted(str(c) for c in phonenumbers.COUNTRY_CODE_TO_REGION_CODE), (
        "regenerate shared/form-engine-vectors/calling-codes.json from phonenumbers"
    )


def test_engine_imports_without_django_or_models():
    code = (
        "import sys; import apps.forms.engine as e; "
        "bad = [m for m in sys.modules if m.startswith('django') or m.endswith('.models')]; "
        "assert not bad, bad"
    )
    subprocess.run([sys.executable, "-c", code], cwd=SERVER, check=True)


def test_every_code_has_a_message():
    assert set(ANSWER_MESSAGES) == set(ANSWER_CODES) == set(CONST_ANSWER_CODES)
    assert set(SCHEMA_MESSAGES) == set(SCHEMA_CODES)
    assert answer_message("nonsense") == ANSWER_MESSAGES["invalid"]


def test_error_messages_maps_codes_to_english():
    assert error_messages({"qemail": ["email", "required"]}) == {
        "qemail": [ANSWER_MESSAGES["email"], ANSWER_MESSAGES["required"]]
    }


def test_phone_examples():
    assert normalize_phone("9876543210") == "+919876543210"
    assert normalize_phone("+44 7911 123456") == "+447911123456"
    assert normalize_phone("hello") is None


def test_default_schema_uses_the_given_declaration_text():
    schema = default_application_schema(DECL)
    assert validate_schema(schema, kind="application") == []
    assert schema["sections"][0]["items"][-1]["label"] == DECL


def test_engine_never_raises_on_odd_answers():
    schema = default_application_schema(DECL)
    for answers in (
        {},
        {"qfullname": None},
        {"qresume": "x"},
        {"qphone": {"a": 1}},
        {"qdeclaration": []},
    ):
        validate_answers(schema, answers)
        validate_answers(schema, answers, partial=True)
        clean_answers(schema, answers)
        knockout_flags(schema, answers)
        visible_question_ids(schema, answers)
    assert validate_answers(schema, "not a dict") != {}
    assert clean_answers(schema, None) == {}


def test_engine_functions_do_not_mutate_their_input():
    schema = default_application_schema(DECL)
    answers = {"qfullname": "  Asha ", "qphone": "9876543210", "qdeclaration": True}
    before = json.dumps([schema, answers], sort_keys=True)
    validate_answers(schema, answers)
    clean_answers(schema, answers)
    knockout_flags(schema, answers)
    assert json.dumps([schema, answers], sort_keys=True) == before


def test_validate_schema_returns_path_code_and_message():
    schema = default_application_schema(DECL)
    schema["schemaVersion"] = 2
    (error,) = validate_schema(schema, kind="application")
    assert set(error) == {"path", "code", "message"}
    assert error["code"] == "schema_version"


def test_validate_schema_survives_garbage():
    for junk in (None, 5, "x", [], {}, {"sections": 5}):
        assert validate_schema(junk, kind="application")
