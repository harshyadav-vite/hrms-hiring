"""C2 injection (U31). Rows: WEB21-A03, WEB25-A05 (OWASP A03:2021 / A05:2025).

* no string-built SQL in server code (grep over the non-test sources, with a reviewed allow-list);
* search and filter parameters with SQL metacharacters behave as text;
* company e-mail templates are a whitelist placeholder engine: no template language, one pass,
  values escaped, a value containing ``{{ x }}`` is plain text (U17 H1 / re-check fix);
* a .docx template with Python-expression placeholders is refused (sandboxed render, U14/U17);
* CSV/XLSX export escapes formula prefixes (D10);
* HTML in names is escaped in e-mails.
"""

from __future__ import annotations

import io
import re
from pathlib import Path

import pytest
from docx import Document as DocxDocument

from core.errors import DomainError
from core.exporter import ExportColumn, build_csv, escape_cell
from core.pdf.docx_tools import docx_fields, render_docx

pytestmark = pytest.mark.django_db

SERVER = Path(__file__).resolve().parents[2]  # .../server
EMAIL_TYPE = "application_received"

# Raw SQL built from strings. Each entry is reviewed: the interpolated value is a model table name,
# a database name or a constant from settings, never request data.
SQL_ALLOW = {
    "apps/applications/factories.py": "test-data helper; database name from settings",
    "core/event_partitions.py": "trigger and table names are code constants for the event partitions",
    "apps/ops/selectors.py": "fixed catalogue queries (database size, table stats) with no request input",
}
RAW_SQL = re.compile(
    r"""(\.raw\(|\.extra\(|RawSQL\(|execute\(\s*f["']|execute\(\s*["'][^"']*["']\s*%|execute\(\s*["'][^"']*["']\s*\+|execute\(\s*[^,)]*\.format\()"""
)


def _non_test_sources():
    for path in SERVER.joinpath("apps").rglob("*.py"):
        parts = set(path.parts)
        if {"tests", "migrations"} & parts or path.name.startswith("test_"):
            continue
        yield path
    for path in SERVER.joinpath("core").rglob("*.py"):
        if {"tests", "migrations", "testing"} & set(path.parts) or path.name.startswith("test_"):
            continue
        yield path


def test_a03_no_string_built_sql_in_server_code():
    """Grep sweep: every raw or string-built query is on the reviewed allow-list above."""
    hits = []
    for path in _non_test_sources():
        rel = path.relative_to(SERVER).as_posix()
        text = path.read_text(encoding="utf-8")
        for number, line in enumerate(text.splitlines(), start=1):
            if RAW_SQL.search(line) and rel not in SQL_ALLOW:
                hits.append(f"{rel}:{number}: {line.strip()[:120]}")
    assert not hits, "string-built SQL outside the allow-list:\n" + "\n".join(hits)


def test_a03_the_allow_list_points_at_real_files():
    for rel in SQL_ALLOW:
        assert SERVER.joinpath(rel).is_file(), rel


@pytest.mark.parametrize("payload", ["' OR 1=1--", "\" OR \"\"=\"", "%' OR '1'='1", "1; DROP TABLE x;--"])
def test_a03_search_with_sql_metacharacters_is_text(api, hr_admin, company, full_pipeline, payload):
    p = full_pipeline("applied", company=company)
    resp = api(hr_admin).get(f"/api/v1/c/{company.slug}/applications", {"search": payload})
    assert resp.status_code == 200, resp.status_code
    body = resp.json()
    rows = body["results"] if isinstance(body, dict) and "results" in body else body
    assert str(p.application.pk) not in {str(r["id"]) for r in rows}


@pytest.mark.parametrize("sort", ["stage;DROP TABLE applications", "-created_at,(select 1)", "__class__"])
def test_a03_sort_and_filter_values_never_reach_sql_unchecked(api, hr_admin, company, sort):
    resp = api(hr_admin).get(f"/api/v1/c/{company.slug}/applications", {"sort": sort, "stage": "' OR 1=1--"})
    assert resp.status_code != 500, resp.status_code


def test_a03_template_has_no_template_language_and_is_refused_at_save():
    from apps.messaging.placeholders import find_problem

    for source in ("{{ request }}", "{% load secrets %}", "{{ candidate_name.__class__ }}", "{{ x|safe }}"):
        assert find_problem(source, EMAIL_TYPE) is not None, source


def test_a03_placeholder_value_containing_braces_is_plain_text():
    """One pass of substitution: a value holding ``{{ request }}`` is printed, never evaluated."""
    from apps.messaging.placeholders import render_html

    out = render_html("<p>Dear {{ candidate_name }}</p>", EMAIL_TYPE, {"candidate_name": "{{ request }}"})
    assert "{{ request }}" in out
    assert "<p>Dear " in out


def test_a03_html_in_a_name_is_escaped_in_the_email():
    from apps.messaging.placeholders import render_html

    out = render_html(
        "<p>Dear {{ candidate_name }}</p>",
        EMAIL_TYPE,
        {"candidate_name": "<img src=x onerror=alert(1)>"},
    )
    assert "<img" not in out
    assert "&lt;img" in out


def _docx_with_paragraphs(*lines: str) -> bytes:
    doc = DocxDocument()
    for line in lines:
        doc.add_paragraph(line)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


@pytest.mark.parametrize(
    "placeholder",
    ["{{ ''.__class__ }}", "{{ request.user }}", "{% for x in y %}{{ x }}{% endfor %}", "{{ config }}"],
)
def test_a03_docx_template_expressions_are_refused(placeholder):
    """The docx merge is a sandboxed engine with plain-string context: expressions are refused."""
    template = _docx_with_paragraphs(f"Dear {placeholder}")
    with pytest.raises(DomainError):
        render_docx(template, {"candidate_name": "Ravi"}, allowed_fields={"candidate_name"})


def test_a03_docx_template_plain_placeholder_still_renders():
    template = _docx_with_paragraphs("Dear {{ candidate_name }}")
    assert "candidate_name" in docx_fields(template)
    out = render_docx(template, {"candidate_name": "Ravi"}, allowed_fields={"candidate_name"})
    text = "\n".join(p.text for p in DocxDocument(io.BytesIO(out)).paragraphs)
    assert "Ravi" in text


def test_a03_csv_export_defuses_formula_prefixes():
    rows = [{"name": '=HYPERLINK("http://evil.example.test","x")'}, {"name": "+1+1"}, {"name": "@SUM(A1)"}]
    data = build_csv(rows, [ExportColumn(key="name", header="Name")]).decode("utf-8-sig")
    assert "'=HYPERLINK" in data
    assert "'+1+1" in data
    assert "'@SUM" in data


def test_a03_escape_cell_leaves_plain_text_alone():
    assert escape_cell("Ravi Kumar") == "Ravi Kumar"
    assert escape_cell(42) == 42
