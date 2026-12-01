"""Engine checks that are not vector cases: shared data stays in sync, purity, messages, edge input."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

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


def _vector_patterns() -> set[str]:
    patterns: set[str] = set()
    for name in json.loads((VECTORS / "index.json").read_text(encoding="utf-8"))["files"]:
        for case in json.loads((VECTORS / name).read_text(encoding="utf-8")):
            sections = (
                case["schema"].get("sections", []) if isinstance(case["schema"], dict) else []
            )
            for s in sections:
                for q in s.get("items", []) if isinstance(s, dict) else []:
                    p = (q.get("validation") or {}).get("pattern") if isinstance(q, dict) else None
                    if isinstance(p, str):
                        patterns.add(p)
    return patterns


def test_every_vector_pattern_is_fast_on_hostile_input():
    import time

    from apps.forms.engine.pattern import compile_pattern, pattern_search

    hostile = [
        "a" * 499 + "!",
        "a" * 250 + "b" * 249 + "!",
        ("ab" * 250)[:499] + "!",
        " " * 499 + "x",
    ]
    accepted = [p for p in _vector_patterns() if compile_pattern(p) is not None]
    assert len(accepted) >= 10
    for pattern in accepted:
        for text in hostile:
            start = time.perf_counter()
            pattern_search(pattern, text)
            assert time.perf_counter() - start < 0.05, pattern


def test_known_redos_patterns_are_refused():
    from apps.forms.engine.pattern import pattern_problem

    for p in (
        "^((a+))+$",
        "^(a|a)*$",
        "^(a+)+$",
        "^(a*)*$",
        "(a|aa)+b",
        "^a*a*a*b$",
        "^(a?){30}a{30}$",
    ):
        assert pattern_problem(p), p


def test_pattern_hostile_length_is_not_scanned():
    from apps.forms.engine.pattern import pattern_search

    assert pattern_search("^a*$", "a" * 500) is True
    assert pattern_search("^a*$", "a" * 501) is False


def _catastrophic():
    import regex

    return regex.compile("^" + "(a|a)" * 30 + "b", regex.ASCII)


def test_patterns_run_on_the_regex_module_with_a_timeout():
    import regex

    from apps.forms.engine.pattern import SEARCH_TIMEOUT, compile_pattern

    compiled = compile_pattern("^[A-Z]{2}[0-9]{4}$")
    assert isinstance(compiled, regex.Pattern)
    assert SEARCH_TIMEOUT <= 0.05
    # the library itself aborts a runaway search
    with pytest.raises(TimeoutError):
        _catastrophic().search("a" * 500, timeout=0.05)


def test_a_search_timeout_is_a_pattern_failure_and_is_logged_without_the_answer(monkeypatch):
    import time

    from structlog.testing import capture_logs

    from apps.forms.engine import pattern as pattern_module

    monkeypatch.setattr(pattern_module, "compile_pattern", lambda p: _catastrophic())
    start = time.perf_counter()
    with capture_logs() as logs:
        assert (
            pattern_module.pattern_search("anything", "a" * 500, question_id="qslow0001") is False
        )
    assert time.perf_counter() - start < 0.5
    (entry,) = [e for e in logs if e["event"] == "forms.pattern.timeout"]
    assert entry["question_id"] == "qslow0001"
    assert "a" * 20 not in json.dumps(entry, default=str)


def test_validate_answers_reports_pattern_when_the_search_times_out(monkeypatch):
    from apps.forms.engine import pattern as pattern_module

    schema = default_application_schema(DECL)
    schema["sections"].append(
        {
            "id": "sextra01",
            "title": "More",
            "items": [
                {
                    "id": "qcode00001",
                    "type": "short_text",
                    "label": "Code",
                    "required": False,
                    "pii": "none",
                    "validation": {"pattern": "^a$"},
                }
            ],
        }
    )
    assert validate_schema(schema, kind="application") == []
    answers = {
        "qfullname": "A",
        "qemail": "a@b.co",
        "qphone": "9876543210",
        "qresume": [{"uploadId": "u1", "filename": "cv.pdf", "sizeBytes": 10}],
        "qdeclaration": True,
        "qcode00001": "a" * 500,
    }
    monkeypatch.setattr(pattern_module, "compile_pattern", lambda p: _catastrophic())
    assert validate_answers(schema, answers) == {"qcode00001": ["pattern"]}


def test_schema_time_probe_refuses_a_pattern_that_times_out(monkeypatch):
    from apps.forms.engine import pattern as pattern_module

    monkeypatch.setattr(pattern_module, "_translate", lambda p: "^" + "(a|a)" * 30 + "b")
    assert pattern_module.pattern_problem("__probe_test_unique__") is True


def test_alternation_product_cap():
    from apps.forms.engine.pattern import pattern_problem

    assert pattern_problem("^" + "(a|a)" * 39 + "b")
    assert pattern_problem("^" + "(a|a)" * 7 + "b")
    assert not pattern_problem("^" + "(a|a)" * 6 + "b")
    assert not pattern_problem("^(?:a|b|c|d|e|f|g|h|i|j)$")
