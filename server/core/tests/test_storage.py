import io
import zipfile

import pytest

from core import registries, storage
from core.errors import DomainError, NotFound, ValidationFailed
from core.models import Document, DocumentBlob, Event
from core.testing.asserts import assert_event, assert_other_company_denied, assert_problem

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _keep_registries():
    """Tests here empty the registries; put back what the app registered (core's own providers)."""
    access, rules = dict(registries.document_access._items), dict(registries.file_rules._items)
    yield
    registries.document_access._items.clear()
    registries.document_access._items.update(access)
    registries.file_rules._items.clear()
    registries.file_rules._items.update(rules)


PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 20
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 20


def make_zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buf.getvalue()


DOCX = make_zip({"[Content_Types].xml": b"<x/>", "word/document.xml": b"<w/>"})
XLSX = make_zip({"[Content_Types].xml": b"<x/>", "xl/workbook.xml": b"<w/>"})
ALL = {"pdf", "jpg", "png", "docx", "xlsx"}


def put(data=PDF, name="cv.pdf", allowed=None, **kw):
    kw.setdefault("owner_type", "tests.file")
    return storage.put_file(
        data=data, filename=name, allowed=allowed or ALL, max_bytes=5 * 1024 * 1024, **kw
    )


@pytest.mark.parametrize(
    ("data", "name", "ctype"),
    [
        (PDF, "cv.pdf", "application/pdf"),
        (PNG, "a.png", "image/png"),
        (JPG, "a.JPG", "image/jpeg"),
        (JPG, "a.jpeg", "image/jpeg"),
        (DOCX, "l.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
        (XLSX, "s.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    ],
)
def test_valid_files_are_accepted_with_sniffed_content_type(data, name, ctype, company):
    doc = put(data, name, company=company)
    assert doc.content_type == ctype and doc.size_bytes == len(data)
    assert storage.read_bytes(doc) == data
    assert doc.owner_id is None and doc.scan_status == "skipped"


def refused(code, **kw):
    with pytest.raises(DomainError) as caught:
        put(**kw)
    assert caught.value.code == code
    assert Document.objects.count() == 0


def test_renamed_exe_as_pdf_is_refused():
    refused("FILE_CONTENT_MISMATCH", data=b"MZ\x90\x00\x03" + b"\x00" * 50, name="cv.pdf")


def test_exe_extension_is_not_allowed():
    refused("FILE_TYPE_NOT_ALLOWED", data=b"MZ\x90\x00", name="setup.exe")


def test_extension_must_match_content():
    refused("FILE_CONTENT_MISMATCH", data=PNG, name="photo.pdf")
    refused("FILE_CONTENT_MISMATCH", data=DOCX, name="book.xlsx")  # docx content, xlsx name
    refused("FILE_CONTENT_MISMATCH", data=XLSX, name="letter.docx")


def test_docx_with_wrong_extension_is_refused_even_when_type_not_allowed():
    refused("FILE_TYPE_NOT_ALLOWED", data=DOCX, name="letter.xlsx", allowed={"docx"})


def test_type_must_be_in_the_allowed_set():
    refused("FILE_TYPE_NOT_ALLOWED", data=PNG, name="a.png", allowed={"pdf"})


def test_zip_without_office_markers_is_refused():
    plain_zip = make_zip({"hello.txt": b"hi"})
    refused("FILE_CONTENT_MISMATCH", data=plain_zip, name="letter.docx")


def test_zip_bomb_is_refused():
    bomb = make_zip({"[Content_Types].xml": b"<x/>", "word/big.xml": b"0" * (51 * 1024 * 1024)})
    assert len(bomb) < 5 * 1024 * 1024  # tiny on the wire, huge when unpacked
    refused("FILE_CONTENT_MISMATCH", data=bomb, name="letter.docx")


def test_too_many_zip_entries_is_refused():
    files = {"[Content_Types].xml": b"<x/>", "word/document.xml": b"<w/>"}
    files.update({f"word/n{i}.xml": b"" for i in range(2100)})
    refused("FILE_CONTENT_MISMATCH", data=make_zip(files), name="letter.docx")


def test_empty_and_oversize_files():
    refused("FILE_EMPTY", data=b"", name="cv.pdf")
    with pytest.raises(DomainError) as caught:
        storage.put_file(
            data=PDF + b"0" * 2000,
            filename="cv.pdf",
            allowed={"pdf"},
            max_bytes=1000,
            owner_type="t",
        )
    assert caught.value.code == "FILE_TOO_LARGE" and caught.value.http_status == 413


def test_same_bytes_twice_stores_one_blob_two_documents(company):
    a, b = put(company=company), put(name="other-name.pdf", company=company)
    assert a.pk != b.pk and a.sha256_id == b.sha256_id
    assert DocumentBlob.objects.count() == 1 and Document.objects.count() == 2


def test_filename_is_sanitised():
    doc = put(name="..\\..\\evil/<script>.pdf")
    assert doc.original_filename == "script.pdf" and "/" not in doc.original_filename


def test_upload_records_event(company, hr_admin):
    doc = put(company=company, actor=hr_admin)
    assert_event("document.uploaded", subject=doc)
    event = Event.objects.get(event_type="document.uploaded")
    assert event.actor_id == hr_admin.id and event.payload["filename"] == "cv.pdf"


def test_attach_links_pending_uploads(company):
    a, b = put(company=company), put(name="b.pdf", company=company)
    owner = company.id
    storage.attach([a.id, b.id], owner_type="applications.resume", owner_id=owner, company=company)
    a.refresh_from_db()
    assert (
        a.owner_id == owner and a.owner_type == "applications.resume" and a.company_id == company.id
    )
    storage.attach(
        [a.id], owner_type="applications.resume", owner_id=owner, company=company
    )  # a retry for the same owner is a no-op


def test_attach_gives_a_candidate_upload_its_company(company):
    pending = put(company=None, owner_type="application.resume")  # uploaded before any application
    assert pending.company_id is None
    storage.attach(
        [pending.id], owner_type="applications.resume", owner_id=company.id, company=company
    )
    pending.refresh_from_db()
    assert pending.company_id == company.id and pending.owner_id == company.id


def test_attach_refuses_files_attached_elsewhere(company):
    a = put(company=company)
    storage.attach([a.id], owner_type="x", owner_id=company.id, company=company)
    with pytest.raises(ValidationFailed) as caught:
        storage.attach([a.id], owner_type="x", owner_id=a.id, company=company)  # another owner
    assert caught.value.code == "FILE_IN_USE"
    a.refresh_from_db()
    assert a.owner_id == company.id  # unchanged


def test_attach_refuses_another_companys_file_without_revealing_it(company, other_company):
    theirs = put(company=other_company)
    with pytest.raises(NotFound) as caught:
        storage.attach([theirs.id], owner_type="x", owner_id=company.id, company=company)
    assert caught.value.code == "FILE_NOT_FOUND"
    theirs.refresh_from_db()
    assert theirs.owner_id is None and theirs.company_id == other_company.id
    with pytest.raises(NotFound) as missing:
        storage.attach(
            ["00000000-0000-7000-8000-000000000000"],
            owner_type="x",
            owner_id=company.id,
            company=company,
        )
    assert missing.value.code == caught.value.code and str(missing.value) == str(caught.value)


def test_attach_is_all_or_nothing(company, other_company):
    mine, theirs = put(company=company), put(company=other_company)
    with pytest.raises(NotFound):
        storage.attach([mine.id, theirs.id], owner_type="x", owner_id=company.id, company=company)
    mine.refresh_from_db()
    assert mine.owner_id is None  # nothing was linked


def test_attach_needs_a_company(company):
    a = put(company=company)
    with pytest.raises(ValueError):
        storage.attach([a.id], owner_type="x", owner_id=company.id, company=None)


@pytest.mark.django_db(transaction=True)
def test_two_owners_racing_for_one_pending_file_only_one_wins(company):
    from concurrent.futures import ThreadPoolExecutor

    from django.db import connections

    doc = put(company=company)
    owners = [company.id, doc.id]

    def claim(owner):
        try:
            storage.attach([doc.id], owner_type="x", owner_id=owner, company=company)
            return "won"
        except ValidationFailed as exc:
            return exc.code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(2) as pool:
        outcomes = sorted(pool.map(claim, owners))
    assert outcomes == ["FILE_IN_USE", "won"]


def test_attach_compares_owner_type_and_owner_id_together(company):
    doc = put(company=company)
    storage.attach([doc.id], owner_type="applications.resume", owner_id=company.id, company=company)
    # same owner id, different owner type: a different owner as far as this file is concerned
    with pytest.raises(ValidationFailed) as caught:
        storage.attach([doc.id], owner_type="jobs.attachment", owner_id=company.id, company=company)
    assert caught.value.code == "FILE_IN_USE"
    with pytest.raises(ValidationFailed):  # same type, different id
        storage.attach([doc.id], owner_type="applications.resume", owner_id=doc.id, company=company)
    doc.refresh_from_db()
    assert (doc.owner_type, doc.owner_id) == ("applications.resume", company.id)
    storage.attach(  # the exact same pair is a harmless retry
        [doc.id], owner_type="applications.resume", owner_id=company.id, company=company
    )


def test_a_pending_upload_can_be_attached_only_once(company):
    doc = put(company=company)
    assert doc.owner_id is None
    storage.attach([doc.id], owner_type="applications.resume", owner_id=company.id, company=company)
    with pytest.raises(ValidationFailed) as caught:
        storage.attach([doc.id], owner_type="applications.resume", owner_id=doc.id, company=company)
    assert caught.value.code == "FILE_IN_USE"


def test_attach_applies_the_target_owner_types_kind_rule(company):
    png = put(
        PNG, "photo.png", company=company, owner_type="loose.upload"
    )  # fine under a loose type
    with pytest.raises(DomainError) as caught:
        storage.attach(
            [png.id],
            owner_type="applications.resume",
            owner_id=company.id,
            company=company,
            allowed={"pdf"},
        )
    assert caught.value.code == "FILE_TYPE_NOT_ALLOWED"
    png.refresh_from_db()
    assert png.owner_id is None and png.owner_type == "loose.upload"  # nothing changed
    storage.attach(
        [png.id],
        owner_type="applications.photo",
        owner_id=company.id,
        company=company,
        allowed={"png", "jpg"},
    )


def test_attach_applies_the_target_owner_types_size_rule(company):
    big = put(PDF + b"0" * 5000, "big.pdf", company=company, owner_type="loose.upload")
    with pytest.raises(DomainError) as caught:
        storage.attach(
            [big.id],
            owner_type="applications.resume",
            owner_id=company.id,
            company=company,
            max_bytes=1000,
        )
    assert caught.value.code == "FILE_TOO_LARGE" and caught.value.http_status == 413
    big.refresh_from_db()
    assert big.owner_id is None


def test_attach_uses_the_registered_rules_for_the_owner_type(company):
    from core.registries import FileRules

    registries.file_rules.register("strict.", FileRules(frozenset({"pdf"}), 2000))
    try:
        png = put(PNG, "a.png", company=company, owner_type="loose.upload")
        with pytest.raises(DomainError) as caught:
            storage.attach([png.id], owner_type="strict.cv", owner_id=company.id, company=company)
        assert caught.value.code == "FILE_TYPE_NOT_ALLOWED"
        ok = put(PDF, "a.pdf", company=company, owner_type="loose.upload")
        storage.attach([ok.id], owner_type="strict.cv", owner_id=company.id, company=company)
        # an explicit rule overrides the registered one, for callers with their own limits
        storage.attach(
            [png.id], owner_type="strict.cv", owner_id=company.id, company=company, allowed={"png"}
        )
        # a type with no rule keeps only the upload-time checks
        other = put(PNG, "b.png", company=company)
        storage.attach([other.id], owner_type="free.thing", owner_id=company.id, company=company)
    finally:
        registries.file_rules.clear()


def test_a_failed_rule_check_attaches_nothing(company):
    good, bad = put(PDF, "g.pdf", company=company), put(PNG, "b.png", company=company)
    with pytest.raises(DomainError):
        storage.attach(
            [good.id, bad.id], owner_type="x", owner_id=company.id, company=company, allowed={"pdf"}
        )
    good.refresh_from_db()
    assert good.owner_id is None


def test_clamav_hook_is_off_by_default_and_blocks_when_infected(settings, monkeypatch):
    assert storage.scan(PDF) == "skipped"
    settings.CLAMAV_ENABLED = True

    class Sock:
        def __init__(self, reply):
            self.reply = reply

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def sendall(self, data):
            pass

        def recv(self, n):
            return self.reply

    monkeypatch.setattr(storage.socket, "create_connection", lambda *a, **k: Sock(b"stream: OK\0"))
    assert storage.scan(PDF) == "clean"
    monkeypatch.setattr(
        storage.socket, "create_connection", lambda *a, **k: Sock(b"stream: Eicar FOUND\0")
    )
    with pytest.raises(DomainError) as caught:
        storage.scan(PDF)
    assert caught.value.code == "FILE_INFECTED"


def test_pdf_helpers():
    from pypdf import PdfWriter

    buf = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(100, 100)
    writer.add_blank_page(100, 100)
    writer.write(buf)
    assert storage.pdf_page_count(buf.getvalue()) == 2
    assert storage.is_valid_pdf(buf.getvalue()) is True
    assert storage.is_valid_pdf(b"%PDF-1.4 garbage") is False
    assert storage.is_valid_pdf(b"hello") is False


# --- staff file endpoints ---


@pytest.fixture
def allow_all():
    registries.document_access.register("tests.file", lambda ctx, doc, action: True)
    yield
    registries.document_access.clear()


@pytest.fixture
def doc(company):
    return put(company=company, name="résumé 1.pdf")


def url(company, doc, action):
    return f"/api/v1/c/{company.slug}/documents/{doc.id}/{action}"


def test_no_provider_means_403(api, hr_admin, company, doc):
    registries.document_access.clear()
    assert_problem(api(hr_admin).get(url(company, doc, "view")), 403, "FORBIDDEN")
    assert_problem(api(hr_admin).get(url(company, doc, "download")), 403, "FORBIDDEN")
    assert_problem(api(hr_admin).post(url(company, doc, "printed")), 403, "FORBIDDEN")
    assert_event("document.viewed", count=0)


def test_provider_can_deny_by_action(api, hr_admin, company, doc):
    registries.document_access.register("tests.file", lambda ctx, d, action: action == "view")
    try:
        assert api(hr_admin).get(url(company, doc, "view")).status_code == 200
        assert api(hr_admin).get(url(company, doc, "download")).status_code == 403
    finally:
        registries.document_access.clear()


def test_longest_prefix_provider_wins(api, hr_admin, company):
    registries.document_access.register("tests", lambda *a: True)
    registries.document_access.register("tests.file.secret", lambda *a: False)
    try:
        allowed = put(company=company, owner_type="tests.file.cv")
        denied = put(company=company, owner_type="tests.file.secret.x")
        assert api(hr_admin).get(url(company, allowed, "view")).status_code == 200
        assert api(hr_admin).get(url(company, denied, "view")).status_code == 403
    finally:
        registries.document_access.clear()


def test_view_headers_and_event(api, hr_admin, company, doc, allow_all):
    resp = api(hr_admin).get(url(company, doc, "view"))
    assert resp.status_code == 200 and resp.content == PDF
    assert resp["Content-Type"] == "application/pdf"
    assert resp["X-Content-Type-Options"] == "nosniff"
    assert resp["Content-Security-Policy"] == "default-src 'none'; sandbox"
    assert resp["Cache-Control"] == "private, no-store"
    disposition = resp["Content-Disposition"]
    assert (
        disposition.startswith("inline;")
        and "filename*=UTF-8''r%C3%A9sum%C3%A9%201.pdf" in disposition
    )
    assert_event("document.viewed", subject=doc)


def test_download_is_an_attachment_and_logged(api, hr_admin, company, doc, allow_all):
    resp = api(hr_admin).get(url(company, doc, "download"))
    assert resp["Content-Disposition"].startswith("attachment;")
    assert_event("document.downloaded", subject=doc)


def test_printed_logs_event_and_replays(api, hr_admin, company, doc, allow_all):
    client = api(hr_admin)
    first = client.post(url(company, doc, "printed"), HTTP_IDEMPOTENCY_KEY="print-key-0001")
    again = client.post(url(company, doc, "printed"), HTTP_IDEMPOTENCY_KEY="print-key-0001")
    assert first.status_code == 204 and again["Idempotent-Replay"] == "true"
    assert_event("document.printed", subject=doc, count=1)


def test_other_company_document_is_404(
    api, outsider, tech_admin, company, other_company, doc, allow_all
):
    assert_other_company_denied(api(outsider), "get", url(company, doc, "view"))
    # a user of the other company asking through *their own* company slug: not found
    resp = api(outsider).get(url(other_company, doc, "view"))
    assert_problem(resp, 404, "NOT_FOUND")
    assert_event("document.viewed", count=0)


def test_unauthenticated_and_unknown_document(api, anon_api, hr_admin, company, doc, allow_all):
    assert_problem(anon_api.get(url(company, doc, "view")), 401, "NOT_AUTHENTICATED")
    resp = api(hr_admin).get(
        f"/api/v1/c/{company.slug}/documents/00000000-0000-7000-8000-000000000000/view"
    )
    assert_problem(resp, 404, "NOT_FOUND")


def test_inactive_document_is_404(api, hr_admin, company, doc, allow_all):
    Document.objects.filter(pk=doc.pk).update(status="inactive")
    assert_problem(api(hr_admin).get(url(company, doc, "view")), 404, "NOT_FOUND")
