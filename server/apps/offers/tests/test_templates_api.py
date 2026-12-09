"""Offer template API: upload checks, versions, check, preview, the job's choice, seeds."""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
import time_machine
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command

from apps.assessments.factories import make_document
from apps.jobs.factories import build_scoping_world
from apps.offers import merge_fields, services
from apps.offers.models import JobOfferTemplate, OfferTemplate
from apps.offers.selectors import job_offer_template
from core import registries, storage
from core.models import Document, Event
from core.pdf import docx_fields, docx_text
from core.pdf.tests import helpers as h
from core.testing.asserts import (
    assert_event,
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)

pytestmark = pytest.mark.django_db

BASE = "/api/v1/c/vdtc/offer-templates"
DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
CLEAN = [
    "Dear {{ candidate_name }},",
    "We offer you {{ designation }} in {{ department }} at {{ location }}.",
    "Join on {{ joining_date }}; accept by {{ accept_by }}.",
]


def docx(lines=None, **kw) -> bytes:
    return h.make_docx(lines or CLEAN, **kw)


def upload(api, user, data=None, *, name=None, filename="offer.docx", **extra):
    body = {"file": SimpleUploadedFile(filename, data if data is not None else docx(), DOCX_TYPE)}
    if name is not None:
        body["name"] = name
    return api(user).post(BASE, body, format="multipart", **extra)


@pytest.fixture
def w(company):
    return build_scoping_world(company)


def make_template(company, *, name="Standard", version=1, lines=None, passed=True, **kw):
    """A stored template row whose file is a real .docx (bypassing the upload checks)."""
    data = docx(lines)
    document = storage.put_file(
        data=data,
        filename="t.docx",
        allowed={"docx"},
        max_bytes=storage.ZIP_MAX_UNCOMPRESSED,
        owner_type=services.TEMPLATE_OWNER,
        company=company,
    )
    return OfferTemplate.objects.create(
        company=company,
        name=name,
        version=version,
        document=document,
        merge_fields=sorted(docx_fields(data)),
        salary_check_passed=passed,
        **kw,
    )


# --- upload ---------------------------------------------------------------------------------------


def test_upload_clean_template(api, hr_admin):
    resp = upload(api, hr_admin, name="Standard offer")
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert (body["name"], body["version"], body["versionCount"]) == ("Standard offer", 1, 1)
    assert body["salaryCheckPassed"] is True and body["isDraftSeed"] is False
    assert body["mergeFields"] == sorted(
        ["candidate_name", "designation", "department", "location", "joining_date", "accept_by"]
    )
    assert body["fileName"] == "offer.docx" and [v["version"] for v in body["versions"]] == [1]
    row = OfferTemplate.objects.get()
    assert row.document.owner_id == row.pk and row.document.owner_type == "offer_template.docx"
    assert_event("offers.template.uploaded", count=1)


def test_name_defaults_to_the_file_name(api, hr_admin):
    body = upload(api, hr_admin, filename="Offer Letter 2027.docx").json()
    assert body["name"] == "Offer Letter 2027"


def test_same_name_again_is_the_next_version_and_old_versions_stay(api, hr_admin):
    first = upload(api, hr_admin, name="Standard").json()
    second = upload(api, hr_admin, docx(CLEAN + ["Welcome aboard."]), name="  standard ").json()
    assert (second["version"], second["name"], second["versionCount"]) == (2, "Standard", 2)
    assert OfferTemplate.objects.count() == 2
    old = OfferTemplate.objects.get(pk=first["id"])
    assert old.version == 1 and old.salary_check_passed
    assert [v["version"] for v in second["versions"]] == [2, 1]


def test_upload_twice_with_the_same_idempotency_key_runs_once(api, hr_admin):
    key = str(uuid.uuid4())
    data = docx()  # a replay carries the same bytes (a new docx embeds a new timestamp)
    one = upload(api, hr_admin, data, name="Standard", HTTP_IDEMPOTENCY_KEY=key)
    two = upload(api, hr_admin, data, name="Standard", HTTP_IDEMPOTENCY_KEY=key)
    assert one.status_code == two.status_code == 201
    assert one.json()["id"] == two.json()["id"] and OfferTemplate.objects.count() == 1
    assert_event("offers.template.uploaded", count=1)


def test_version_bump_runs_once_per_idempotency_key(api, hr_admin):
    upload(api, hr_admin, name="Standard")
    key = str(uuid.uuid4())
    data = docx(CLEAN + ["Welcome aboard."])
    for _ in range(2):
        resp = upload(api, hr_admin, data, name="Standard", HTTP_IDEMPOTENCY_KEY=key)
        assert resp.status_code == 201
    assert sorted(OfferTemplate.objects.values_list("version", flat=True)) == [1, 2]


def test_two_companies_number_versions_separately(api, hr_admin, outsider, other_company):
    upload(api, hr_admin, name="Standard")
    resp = api(outsider).post(
        "/api/v1/c/vite/offer-templates",
        {"file": SimpleUploadedFile("o.docx", docx(), DOCX_TYPE), "name": "Standard"},
        format="multipart",
    )
    assert resp.status_code == 201 and resp.json()["version"] == 1


@pytest.mark.parametrize(
    "line",
    [
        "Your salary will be discussed.",
        "Annual CTC applies.",
        "Compensation is agreed separately.",
        "Remuneration as agreed.",
        "A monthly stipend is paid.",
        "That is 6 LPA in total.",
        "Paid per annum.",
        "A house allowance applies.",
        "Gross pay is higher",
        "Your basic pay is fixed.",
        "The take-home is lower.",
        "Six lakh a year",
        "INR 50000",
        "Rs. 5,00,000",
        "\u20b96 LPA",
        "\u20b9",
    ],
)
def test_salary_words_are_refused_with_their_line(api, hr_admin, line):
    before = Document.objects.count()
    resp = upload(api, hr_admin, docx(CLEAN + [line]), name="Salary test")
    body = assert_problem(resp, 400, "SALARY_WORDS_FOUND")
    assert body["fieldErrors"]["lines"] == [line]
    assert not OfferTemplate.objects.exists()
    assert Document.objects.count() == before  # nothing stored for a refused upload
    assert_event("offers.template.rejected", count=1)


def test_every_matching_line_is_listed(api, hr_admin):
    lines = CLEAN + ["Your salary is fixed.", "Fine line.", "Allowance: none", "Paid in Rs. 5000"]
    body = assert_problem(upload(api, hr_admin, docx(lines)), 400, "SALARY_WORDS_FOUND")
    assert body["fieldErrors"]["lines"] == [
        "Your salary is fixed.",
        "Allowance: none",
        "Paid in Rs. 5000",
    ]


def test_salary_words_in_header_footer_and_table_are_found(api, hr_admin):
    for kw in ({"header": "CTC details"}, {"footer": "per annum"}, {"table": [["Gross", "x"]]}):
        resp = upload(api, hr_admin, docx(**kw))
        assert_problem(resp, 400, "SALARY_WORDS_FOUND")


def test_a_salary_merge_field_is_refused_as_unknown(api, hr_admin):
    body = assert_problem(
        upload(api, hr_admin, docx(CLEAN + ["Pay: {{ salary }}"])), 400, "UNKNOWN_MERGE_FIELD"
    )
    assert body["fieldErrors"]["mergeFields"] == ["salary"]
    assert "salary" not in merge_fields.ALLOWED


@pytest.mark.parametrize("field", ["ctc", "basic_pay", "amount", "candidate.name", "name"])
def test_other_unknown_fields_are_named(api, hr_admin, field):
    resp = upload(api, hr_admin, docx(CLEAN + ["X {{ " + field + " }}"]))
    body = assert_problem(resp, 400, "UNKNOWN_MERGE_FIELD")
    assert body["fieldErrors"]["mergeFields"]


def test_expressions_in_a_template_are_refused(api, hr_admin):
    resp = upload(api, hr_admin, docx(CLEAN + ["{{ ''.__class__.__mro__ }}"]))
    body = assert_problem(resp, 400, "UNKNOWN_MERGE_FIELD")
    assert "{{ ''.__class__.__mro__ }}" in body["fieldErrors"]["mergeFields"]


@pytest.mark.parametrize(
    "factory",
    [
        h.with_macro,
        h.with_external_hyperlink,
        h.with_external_image,
        h.with_ole_object,
        lambda d: h.with_field(d, 'INCLUDETEXT "file:///C:/Windows/win.ini"'),
        h.with_doctype,
    ],
)
def test_malicious_documents_are_refused(api, hr_admin, factory):
    before = Document.objects.count()
    resp = upload(api, hr_admin, factory(docx()))
    assert_problem(resp, 400, "DOCX_UNSAFE")
    assert Document.objects.count() == before and not OfferTemplate.objects.exists()
    assert_event("offers.template.rejected", count=1)


def test_oversized_and_bomb_uploads_are_refused(api, hr_admin):
    assert_problem(upload(api, hr_admin, h.oversized_docx()), 413, "FILE_TOO_LARGE")
    resp = upload(api, hr_admin, h.zip_bomb_docx())
    assert resp.status_code == 400 and resp.json()["code"] in {
        "FILE_CONTENT_MISMATCH",
        "DOCX_UNSAFE",
    }
    assert not OfferTemplate.objects.exists()


def test_only_docx_files(api, hr_admin):
    assert_problem(
        upload(api, hr_admin, b"%PDF-1.4 x", filename="a.pdf"), 400, "FILE_TYPE_NOT_ALLOWED"
    )
    assert_problem(
        upload(api, hr_admin, b"not a zip", filename="a.docx"), 400, "FILE_CONTENT_MISMATCH"
    )
    resp = api(hr_admin).post(BASE, {"name": "x"}, format="multipart")
    assert_problem(resp, 400, "VALIDATION_ERROR")


# --- permissions ----------------------------------------------------------------------------------------


def test_permission_matrix(api, hr_admin, hiring_manager, recruiter, panel_user, outsider):
    assert_permission_matrix(
        BASE,
        "get",
        allowed=[hr_admin, hiring_manager, recruiter],
        denied=[panel_user, outsider],
    )
    for user, expected in (
        (hr_admin, 201),
        (hiring_manager, 201),
        (recruiter, 403),
        (panel_user, 403),
    ):
        resp = upload(api, user, name=f"By {user.pk}")
        assert resp.status_code == expected, (user.email, resp.status_code)
    assert_other_company_denied(api(outsider), "get", BASE)


def test_check_preview_and_detail_need_the_right_keys(
    api, company, hr_admin, hiring_manager, recruiter, panel_user, outsider
):
    template = make_template(company)
    for suffix in ("/check", "/preview"):
        url = f"{BASE}/{template.pk}{suffix}"
        for user in (recruiter, panel_user):
            assert_problem(api(user).post(url), 403, "FORBIDDEN")
        assert_other_company_denied(api(outsider), "post", url)
    detail = f"{BASE}/{template.pk}"
    for user in (hr_admin, hiring_manager, recruiter):
        assert api(user).get(detail).status_code == 200
    assert_problem(api(panel_user).get(detail), 403, "FORBIDDEN")
    assert_other_company_denied(api(outsider), "get", detail)


def test_template_of_another_company_is_a_404(api, other_company, hr_admin):
    foreign = make_template(other_company, name="Theirs")
    for method, suffix in (("get", ""), ("post", "/check"), ("post", "/preview")):
        resp = getattr(api(hr_admin), method)(f"{BASE}/{foreign.pk}{suffix}")
        assert_problem(resp, 404, "NOT_FOUND")


# --- list, detail, fields ---------------------------------------------------------------------------------


def test_list_shows_latest_versions_search_and_all_versions(api, company, hr_admin):
    make_template(company, name="Alpha", version=1)
    make_template(company, name="Alpha", version=2)
    make_template(company, name="Beta", version=1)
    rows = api(hr_admin).get(BASE).json()
    assert [(r["name"], r["version"], r["versionCount"]) for r in rows["results"]] == [
        ("Alpha", 2, 2),
        ("Beta", 1, 1),
    ]
    assert rows["count"] == 2
    every = api(hr_admin).get(f"{BASE}?versions=all").json()["results"]
    assert len(every) == 3
    found = api(hr_admin).get(f"{BASE}?search=bet").json()["results"]
    assert [r["name"] for r in found] == ["Beta"]
    assert api(hr_admin).get(f"{BASE}?isDraftSeed=true").json()["results"] == []


def test_list_never_shows_another_companys_templates(api, company, other_company, hr_admin):
    make_template(other_company, name="Theirs")
    assert api(hr_admin).get(BASE).json()["results"] == []


def test_fields_endpoint_lists_twelve_fields_and_no_salary(api, hr_admin):
    fields = api(hr_admin).get(f"{BASE}/fields").json()["fields"]
    assert [f["name"] for f in fields] == list(merge_fields.MERGE_FIELDS) and len(fields) == 12
    assert not [f for f in fields if "salary" in f["name"] or "ctc" in f["name"]]


# --- check ------------------------------------------------------------------------------------------------


def test_check_passes_a_clean_template(api, company, hr_admin):
    template = make_template(company, passed=False)
    body = api(hr_admin).post(f"{BASE}/{template.pk}/check").json()
    assert body["passed"] is True and body["lines"] == [] and body["unknownFields"] == []
    template.refresh_from_db()
    assert template.salary_check_passed is True
    assert_event("offers.template.checked", count=1)


def test_check_reports_everything_and_flips_the_flag(api, company, hr_admin):
    template = make_template(
        company, lines=CLEAN + ["Gross pay Rs. 5000", "Pay {{ salary }}"], passed=True
    )
    body = api(hr_admin).post(f"{BASE}/{template.pk}/check").json()
    assert body["passed"] is False
    assert body["lines"] == ["Gross pay Rs. 5000", "Pay {{ salary }}"]
    assert body["unknownFields"] == ["salary"]
    template.refresh_from_db()
    assert template.salary_check_passed is False


def test_check_reports_an_unsafe_stored_file(api, company, hr_admin):
    data = h.with_macro(docx())
    document = make_document(company, owner_type="offer_template.docx", name="x.docx", data=data)
    template = OfferTemplate.objects.create(
        company=company, name="Hostile", version=1, document=document, salary_check_passed=True
    )
    body = api(hr_admin).post(f"{BASE}/{template.pk}/check").json()
    assert body["passed"] is False and "macro" in body["unsafe"]
    template.refresh_from_db()
    assert template.salary_check_passed is False


def test_check_twice_changes_nothing_more(api, company, hr_admin):
    template = make_template(company)
    for _ in range(2):
        assert api(hr_admin).post(f"{BASE}/{template.pk}/check").json()["passed"] is True
    template.refresh_from_db()
    assert template.salary_check_passed is True


# --- the filled letter -----------------------------------------------------------------------------------------


def test_filled_letter_check_catches_words_that_came_in_through_values():
    from core.errors import ValidationFailed
    from core.pdf import render_docx

    template = docx(["Offer for {{ designation }}"])
    ok = render_docx(template, {"designation": "Audit Associate"}, allowed_fields={"designation"})
    services.check_filled_letter(ok)
    bad = render_docx(
        template, {"designation": "Stipend Associate (Rs. 5000)"}, allowed_fields={"designation"}
    )
    with pytest.raises(ValidationFailed) as err:
        services.check_filled_letter(bad)
    assert err.value.code == "SALARY_WORDS_FOUND"
    assert err.value.field_errors["lines"] == ["Offer for Stipend Associate (Rs. 5000)"]


# --- preview (conversion stubbed here; the real one is in the libreoffice test below) -----------------------------


@pytest.fixture
def fake_pdf(monkeypatch):
    import io

    from pypdf import PdfWriter

    out = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.write(out)
    seen: list[bytes] = []

    def convert(data, **kwargs):
        seen.append(data)
        return out.getvalue()

    monkeypatch.setattr(services, "docx_to_pdf", convert)
    return seen


def test_template_preview_holds_no_transaction_during_the_conversion(
    api, company, hr_admin, fake_pdf, monkeypatch
):
    """M2: the request transaction is not open while LibreOffice runs (savepoint depth 0 here, the
    test's own transaction being the only one; a wrapped handler would show 1)."""
    from django.db import connection

    depth: list[int] = []
    real = services.docx_to_pdf

    def watching(data, **kwargs):
        depth.append(len(connection.savepoint_ids))
        return real(data, **kwargs)

    monkeypatch.setattr(services, "docx_to_pdf", watching)
    template = make_template(company)
    assert api(hr_admin).post(f"{BASE}/{template.pk}/preview").status_code == 201
    assert depth == [0]


def test_preview_renders_sample_values_and_returns_a_viewable_pdf_document(
    api, company, hr_admin, fake_pdf
):
    template = make_template(company)
    resp = api(hr_admin).post(f"{BASE}/{template.pk}/preview")
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert body["pageCount"] == 1 and body["fileName"].startswith("preview-Standard-v1")
    lines = docx_text(fake_pdf[0])
    assert "Dear Sample Candidate," in lines and not any("{{" in line for line in lines)
    view = api(hr_admin).get(f"/api/v1/c/vdtc/documents/{body['documentId']}/view")
    assert view.status_code == 200 and view["Content-Type"] == "application/pdf"
    document = Document.objects.get(pk=body["documentId"])
    assert (document.owner_type, document.owner_id) == ("offer_template.preview", template.pk)
    assert_event("offers.template.previewed", count=1)


def test_preview_documents_follow_the_template_access_rules(
    api, company, hr_admin, hiring_manager, recruiter, panel_user, outsider, other_company, fake_pdf
):
    template = make_template(company)
    doc_id = api(hr_admin).post(f"{BASE}/{template.pk}/preview").json()["documentId"]
    url = f"/api/v1/c/vdtc/documents/{doc_id}/view"
    for user in (hiring_manager, recruiter):
        assert api(user).get(url).status_code == 200
    assert_problem(api(panel_user).get(url), 403, "FORBIDDEN")
    assert_problem(api(outsider).get(f"/api/v1/c/vite/documents/{doc_id}/view"), 404, "NOT_FOUND")
    # the template file itself too
    file_url = f"/api/v1/c/vdtc/documents/{template.document_id}/download"
    assert api(hr_admin).get(file_url).status_code == 200
    assert_problem(api(panel_user).get(file_url), 403, "FORBIDDEN")


def test_preview_is_refused_when_the_template_no_longer_passes(api, company, hr_admin, fake_pdf):
    template = make_template(company, lines=CLEAN + ["Gross pay"])
    assert_problem(api(hr_admin).post(f"{BASE}/{template.pk}/preview"), 400, "SALARY_WORDS_FOUND")
    assert fake_pdf == []


def test_preview_is_rate_limited(api, company, hr_admin, fake_pdf):
    template = make_template(company)
    # fixed one-minute windows: keep every call inside one (a past moment, tokens issued inside it)
    with time_machine.travel(dt.datetime(2026, 12, 1, 10, 0, 5, tzinfo=dt.UTC), tick=False):
        client = api(hr_admin)
        codes = [client.post(f"{BASE}/{template.pk}/preview").status_code for _ in range(12)]
    assert codes.count(201) == services.PREVIEWS_PER_MINUTE and codes[-1] == 429


@pytest.mark.libreoffice
def test_preview_with_real_libreoffice_returns_a_pdf(api, company, hr_admin, monkeypatch):
    from core.pdf import convert

    template = make_template(company)
    real = convert.docx_to_pdf
    monkeypatch.setattr(services, "docx_to_pdf", lambda data, **kw: real(data, timeout=400))
    resp = api(hr_admin).post(f"{BASE}/{template.pk}/preview")
    assert resp.status_code == 201, resp.content
    doc_id = resp.json()["documentId"]
    data = storage.read_bytes(Document.objects.get(pk=doc_id))
    assert storage.is_valid_pdf(data) and storage.pdf_page_count(data) >= 1
    from core.pdf import pdf_text

    assert "Dear Sample Candidate" in " ".join(pdf_text(data))


# --- the job's choice (tab 6) ---------------------------------------------------------------------------------------


def job_url(job):
    return f"/api/v1/c/{job.company.slug}/jobs/{job.pk}/offer-template"


def test_pick_a_template_and_upgrade_to_the_latest_version(api, w, company):
    one = make_template(company, name="Standard", version=1)
    assert api(w.hm).get(job_url(w.j1)).json() == {"template": None, "effective": None}
    body = api(w.hm).put(job_url(w.j1), {"templateId": str(one.pk)}).json()
    assert body["template"]["id"] == str(one.pk) and body["effective"]["version"] == 1
    two = make_template(company, name="standard", version=2)  # uploaded later: letters use v2
    body = api(w.hm).get(job_url(w.j1)).json()
    assert body["template"]["version"] == 1 and body["effective"]["id"] == str(two.pk)
    assert job_offer_template(w.j1).pk == two.pk
    assert_event("offers.job_template.set", count=1)


def test_picking_the_same_template_twice_changes_nothing_more(api, w, company):
    template = make_template(company)
    for _ in range(2):
        api(w.hm).put(job_url(w.j1), {"templateId": str(template.pk)})
    assert JobOfferTemplate.objects.count() == 1
    assert_event("offers.job_template.set", count=1)


def test_clear_the_choice(api, w, company):
    template = make_template(company)
    api(w.hr).put(job_url(w.j1), {"templateId": str(template.pk)})
    assert api(w.hr).put(job_url(w.j1), {"templateId": None}).json() == {
        "template": None,
        "effective": None,
    }
    assert not JobOfferTemplate.objects.exists()
    assert api(w.hr).put(job_url(w.j1), {"templateId": None}).status_code == 200  # again: fine


def test_cannot_pick_foreign_unknown_or_failing_templates(api, w, company, other_company):
    foreign = make_template(other_company, name="Theirs")
    failing = make_template(company, name="Bad", passed=False)
    for value, code in (
        (str(foreign.pk), "VALIDATION_ERROR"),
        (str(uuid.uuid4()), "VALIDATION_ERROR"),
        ("not-a-uuid", "VALIDATION_ERROR"),
        (str(failing.pk), "SALARY_WORDS_FOUND"),
    ):
        assert_problem(api(w.hr).put(job_url(w.j1), {"templateId": value}), 400, code)
    assert not JobOfferTemplate.objects.exists()


def test_job_template_permissions(api, w, company, outsider):
    template = make_template(company)
    put = lambda user: api(user).put(job_url(w.j1), {"templateId": str(template.pk)})  # noqa: E731
    assert put(w.hr).status_code == 200 and put(w.hm).status_code == 200
    assert_problem(put(w.rec), 403, "FORBIDDEN")  # the recruiter reads but does not choose
    assert api(w.rec).get(job_url(w.j1)).status_code == 200
    for user in (
        w.panel_user,
        w.nobody,
    ):  # no offers key at all: refused before the job is looked up
        assert_problem(api(user).get(job_url(w.j1)), 403, "FORBIDDEN")
        assert_problem(put(user), 403, "FORBIDDEN")
    assert_problem(api(w.hm).get(job_url(w.j2)), 404, "NOT_FOUND")  # another department's job
    assert_other_company_denied(api(outsider), "get", job_url(w.j1))
    assert_other_company_denied(api(outsider), "put", job_url(w.j1), {"templateId": None})


def test_readiness_needs_a_usable_template(api, w, company):
    ready = registries.job_readiness.get("offers")
    assert ready(w.j1) == ["OFFER_TEMPLATE_MISSING"]
    template = make_template(company)
    api(w.hm).put(job_url(w.j1), {"templateId": str(template.pk)})
    assert ready(w.j1) == []
    # the newest version stops passing its checks: the job is not ready until HR fixes it
    make_template(company, version=2, lines=CLEAN + ["Gross pay"], passed=False)
    assert ready(w.j1) == ["OFFER_TEMPLATE_MISSING"]


def test_clone_hook_copies_the_choice_and_is_safe_to_repeat(api, w, company, ctx_for):
    template = make_template(company)
    api(w.hr).put(job_url(w.j1), {"templateId": str(template.pk)})
    newer = make_template(company, version=2)
    hook = registries.job_clone_hooks.get("offers")
    ctx = ctx_for(w.hr, company)
    hook(source_job=w.j1, new_job=w.j2, ctx=ctx)
    hook(source_job=w.j1, new_job=w.j2, ctx=ctx)
    assert JobOfferTemplate.objects.get(job_post=w.j2).template_id == newer.pk
    hook(source_job=w.jn, new_job=w.jp, ctx=ctx)  # nothing chosen on the source
    assert not JobOfferTemplate.objects.filter(job_post=w.jp).exists()


# --- DRAFT seeds (I03) -------------------------------------------------------------------------------------------


def test_seed_command_creates_one_draft_per_company_and_is_idempotent(
    company, other_company, capsys
):
    call_command("seed_offer_templates")
    assert OfferTemplate.objects.count() == 2
    before = list(OfferTemplate.objects.order_by("company__slug").values_list("pk", "version"))
    events = Event.objects.count()
    call_command("seed_offer_templates")  # runs twice: nothing new
    assert OfferTemplate.objects.count() == 2
    assert (
        list(OfferTemplate.objects.order_by("company__slug").values_list("pk", "version")) == before
    )
    assert Event.objects.filter(event_type="offers.template.uploaded").count() == 2
    assert Event.objects.count() >= events
    for template in OfferTemplate.objects.all():
        assert template.is_draft_seed and template.salary_check_passed and template.version == 1


def test_seed_is_valid_complete_and_safe(company):
    call_command("seed_offer_templates")
    template = OfferTemplate.objects.get(company=company)
    data = storage.read_bytes(template.document)
    lines = docx_text(data)
    assert lines[0] == "DRAFT \u2014 replace before use"
    assert docx_fields(data) == set(merge_fields.MERGE_FIELDS)  # every field, nothing else
    assert services.analyse(data).passed
    assert template.merge_fields == sorted(merge_fields.MERGE_FIELDS)


def test_seed_does_not_touch_what_hr_uploaded_or_replaced(api, company, hr_admin):
    call_command("seed_offer_templates")
    upload(api, hr_admin, name="Real offer")
    api_bytes = OfferTemplate.objects.filter(name="Real offer").count()
    call_command("seed_offer_templates")
    assert OfferTemplate.objects.filter(company=company).count() == 2 and api_bytes == 1
    # HR replaces the draft by uploading a new version of it: the seed stays a single draft
    upload(api, hr_admin, name="Offer letter (DRAFT)")
    call_command("seed_offer_templates")
    assert OfferTemplate.objects.filter(company=company, is_draft_seed=True).count() == 1
    assert OfferTemplate.objects.filter(company=company, name="Offer letter (DRAFT)").count() == 2


def test_seed_can_be_chosen_previewed_and_is_marked(api, w, company, hr_admin, fake_pdf):
    call_command("seed_offer_templates")
    seed = OfferTemplate.objects.get(company=company)
    row = api(hr_admin).get(BASE).json()["results"][0]
    assert row["isDraftSeed"] is True and row["name"] == "Offer letter (DRAFT)"
    assert api(w.hr).put(job_url(w.j1), {"templateId": str(seed.pk)}).status_code == 200
    assert api(hr_admin).post(f"{BASE}/{seed.pk}/preview").status_code == 201
    assert any("DRAFT" in line for line in docx_text(fake_pdf[0]))
