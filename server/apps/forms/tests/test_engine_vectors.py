"""Run the shared JSON vectors (shared/form-engine-vectors) through the Python engine.

The client runs the very same files (client/src/form-engine/engine/vectors.test.ts); a vector added
to a file is therefore checked on both sides, and the file list itself is pinned by index.json.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from apps.forms.engine import (
    clean_answers,
    default_application_schema,
    knockout_flags,
    validate_answers,
    validate_schema,
    visible_question_ids,
)

VECTOR_DIR = Path(__file__).resolve().parents[4] / "shared" / "form-engine-vectors"
INDEX = json.loads((VECTOR_DIR / "index.json").read_text(encoding="utf-8"))["files"]
ANSWER_FILES = [f for f in INDEX if f != "schema.json"]


def _load(name: str) -> list[dict]:
    return json.loads((VECTOR_DIR / name).read_text(encoding="utf-8"))


def _cases(names: list[str]) -> list:
    out = []
    for name in names:
        for case in _load(name):
            out.append(pytest.param(case, id=f"{name}:{case['name']}"))
    return out


def _codes(errors: list[dict]) -> list[str]:
    return sorted({e["code"] for e in errors})


def test_vector_directory_matches_the_index():
    on_disk = sorted(
        p.name
        for p in VECTOR_DIR.glob("*.json")
        if p.name not in ("index.json", "calling-codes.json")
    )
    assert on_disk == sorted(INDEX)


def test_there_are_enough_vectors():
    assert sum(len(_load(f)) for f in INDEX) >= 40


def test_vector_names_are_unique_per_file():
    for name in INDEX:
        names = [c["name"] for c in _load(name)]
        assert len(names) == len(set(names)), name


@pytest.mark.parametrize("case", _cases(["schema.json"]))
def test_schema_vectors(case):
    kind = case.get(
        "kind", case["schema"].get("kind") if isinstance(case["schema"], dict) else "application"
    )
    got = _codes(validate_schema(case["schema"], kind=kind))
    assert got == sorted(set(case["expect"]["schemaErrors"]))


@pytest.mark.parametrize("case", _cases(ANSWER_FILES))
def test_answer_vectors(case):
    schema, answers, expect = case["schema"], case["answers"], case["expect"]
    assert validate_schema(schema, kind=schema["kind"]) == [], "vector schemas must be valid"
    partial = bool(case.get("partial"))
    errors = validate_answers(schema, answers, partial=partial)
    assert {k: sorted(v) for k, v in errors.items()} == {
        k: sorted(v) for k, v in expect["errors"].items()
    }
    assert sorted(visible_question_ids(schema, answers)) == sorted(expect["visible"])
    assert sorted(f["questionId"] for f in knockout_flags(schema, answers)) == sorted(
        expect["knockout"]
    )
    if "clean" in expect:
        assert clean_answers(schema, answers) == expect["clean"]


def test_default_application_schema_is_the_vector_default_block():
    from apps.forms.engine.constants import DEFAULT_BLOCK

    declaration = "The information I have given is true and complete."
    built = default_application_schema(declaration)
    assert validate_schema(built, kind="application") == []
    first = _load("schema.json")[0]
    assert first["name"] == "default application schema is valid"
    assert built == first["schema"]
    assert [q["id"] for q in built["sections"][0]["items"]] == [d[0] for d in DEFAULT_BLOCK]
