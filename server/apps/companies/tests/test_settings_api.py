import io

import pytest
from django.core.management import call_command

from apps.companies.models import Company
from core.models import Event
from core.testing.asserts import (
    assert_no_internal_fields,
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _fresh_origin_cache():
    from core.middleware import clear_public_origins_cache

    clear_public_origins_cache()
    yield
    clear_public_origins_cache()


PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 64


def url(company, tail):
    return f"/api/v1/c/{company.slug}/{tail}"


def upload(name, data):
    f = io.BytesIO(data)
    f.name = name
    return f


# --- seed ---


def test_seed_twice_is_two_companies_and_edits_survive():
    call_command("seed_companies")
    Company.objects.filter(slug="vdtc").update(name="Edited Name", allowed_email_domains=["x.in"])
    call_command("seed_companies")  # runs twice
    assert Company.objects.count() == 2
    vdtc = Company.objects.get(slug="vdtc")
    assert vdtc.name == "Edited Name" and vdtc.allowed_email_domains == ["x.in"]
    vite = Company.objects.get(slug="vite")
    assert vite.code == "VITE" and vite.allowed_email_domains == ["vite.co.in"]
    assert vite.brand_tokens["primary"] == "#1B2A4A"  # E02: VDTC branding
    assert "https://www.vite.co.in" in vite.allowed_origins


def test_seed_gives_every_company_the_employment_types_and_adds_nothing_on_rerun():
    services = pytest.importorskip("apps.masters.services")  # U09; skipped until it has merged
    if not hasattr(services, "seed_employment_types"):
        pytest.skip("U09 seed_employment_types is not available yet")
    from apps.masters.models import EmploymentType

    call_command("seed_companies")
    expected = {"Full-time", "Part-time", "Contract", "Internship", "Articleship", "Trainee"}
    for company in Company.objects.all():
        assert (
            set(EmploymentType.objects.filter(company=company).values_list("name", flat=True))
            == expected
        )
    before = EmploymentType.objects.count()
    call_command("seed_companies")  # runs twice
    assert EmploymentType.objects.count() == before == 12


# --- settings ---


def test_get_and_patch_settings(api, tech_admin, company):
    client = api(tech_admin)
    got = client.get(url(company, "settings")).json()
    assert got["slug"] == "vdtc" and got["logoUrl"] is None and got["setupComplete"] is True
    resp = client.patch(
        url(company, "settings"),
        {
            "name": "  VDTC Ltd ",
            "brandTokens": {"primary": "#112233", "headingFont": "Inter"},
            "code": "vdt2",
            "expectedUpdatedAt": got["updatedAt"],
        },
    )
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert body["name"] == "VDTC Ltd" and body["code"] == "VDT2"
    assert body["brandTokens"]["primary"] == "#112233"
    assert body["brandTokens"]["accent"] == "#E8692E"  # merged, not replaced
    event = Event.objects.filter(event_type="companies.company.updated").latest("occurred_at")
    assert event.payload["after"]["code"] == "VDT2"


def test_patch_twice_is_a_no_op_second_time(api, tech_admin, company):
    client = api(tech_admin)
    client.patch(url(company, "settings"), {"address": "12 Main Road"})
    client.patch(url(company, "settings"), {"address": "12 Main Road"})
    assert Event.objects.filter(event_type="companies.company.updated").count() == 1


def test_patch_validation_and_stale_write(api, tech_admin, company, other_company):
    client = api(tech_admin)
    r = client.patch(url(company, "settings"), {"brandTokens": {"primary": "red"}})
    assert r.status_code == 400 and "brandTokens.primary" in r.json()["fieldErrors"]
    r = client.patch(url(company, "settings"), {"code": other_company.code})
    assert r.status_code == 400 and "code" in r.json()["fieldErrors"]
    r = client.patch(url(company, "settings"), {"expectedUpdatedAt": "2020-01-01T00:00:00Z"})
    assert_problem(r, 409, "STALE_WRITE")


# --- domains ---


def test_allowed_domains_put_and_validation(api, tech_admin, company):
    client = api(tech_admin)
    r = client.put(
        url(company, "allowed-domains"), {"domains": ["VDTC.co.in", "Careers.vdtc.co.in"]}
    )
    assert r.status_code == 200, r.content
    assert r.json()["domains"] == ["careers.vdtc.co.in", "vdtc.co.in"]
    for bad in ("*.vdtc.co.in", "vdtc.co.in/x", "@vdtc.co.in", "localhost"):
        r = client.put(url(company, "allowed-domains"), {"domains": [bad]})
        assert r.status_code == 400, bad
    assert client.get(url(company, "allowed-domains")).json()["domains"] == [
        "careers.vdtc.co.in",
        "vdtc.co.in",
    ]


# --- origins ---


def test_allowed_origins_put_clears_cache_and_feeds_cors(
    api, tech_admin, company, anon_api, on_commit
):
    from core.middleware import public_origins

    client = api(tech_admin)
    public_origins()  # warm the cache
    with on_commit():
        r = client.put(
            url(company, "allowed-origins"), {"origins": ["https://Careers.Example.org/"]}
        )
    assert r.status_code == 200 and r.json()["origins"] == ["https://careers.example.org"]
    assert "https://careers.example.org" in public_origins()  # cache was cleared
    r = client.put(url(company, "allowed-origins"), {"origins": ["http://evil.example.org"]})
    assert r.status_code == 400
    r = client.put(url(company, "allowed-origins"), {"origins": ["https://a.org/path"]})
    assert r.status_code == 400


def test_seeded_origin_may_read_public_logo(tech_admin, api, anon_api):
    call_command("seed_companies")
    vdtc = Company.objects.get(slug="vdtc")
    api(tech_admin).post(
        url(vdtc, "settings/logo"), {"file": upload("logo.png", PNG)}, format="multipart"
    )
    resp = anon_api.get("/api/v1/public/companies/vdtc/logo", HTTP_ORIGIN="https://www.vdtc.co.in")
    assert resp.status_code == 200
    assert resp["Access-Control-Allow-Origin"] == "https://www.vdtc.co.in"
    assert "Access-Control-Allow-Credentials" not in resp
    resp = anon_api.get("/api/v1/public/companies/vdtc/logo", HTTP_ORIGIN="https://evil.example")
    assert "Access-Control-Allow-Origin" not in resp


# --- logo ---


def test_logo_upload_public_read_replace_remove(api, tech_admin, company, anon_api):
    client = api(tech_admin)
    r = client.post(
        url(company, "settings/logo"), {"file": upload("logo.png", PNG)}, format="multipart"
    )
    assert r.status_code == 200, r.content
    assert r.json()["logoUrl"].startswith("/api/v1/public/companies/vdtc/logo")
    resp = anon_api.get("/api/v1/public/companies/vdtc/logo")
    assert resp.status_code == 200 and resp["Content-Type"] == "image/png"
    assert resp["Cache-Control"] == "public, max-age=3600"
    assert resp["X-Content-Type-Options"] == "nosniff" and resp.content == PNG
    etag = resp["ETag"]
    assert (
        anon_api.get("/api/v1/public/companies/vdtc/logo", HTTP_IF_NONE_MATCH=etag).status_code
        == 304
    )
    # an <img> may ask for image/png only
    assert (
        anon_api.get("/api/v1/public/companies/vdtc/logo", HTTP_ACCEPT="image/png").status_code
        == 200
    )
    client.post(
        url(company, "settings/logo"), {"file": upload("logo2.jpg", JPG)}, format="multipart"
    )
    assert anon_api.get("/api/v1/public/companies/vdtc/logo")["Content-Type"] == "image/jpeg"
    client.delete(url(company, "settings/logo"))
    client.delete(url(company, "settings/logo"))  # runs twice: no error
    missing = anon_api.get("/api/v1/public/companies/vdtc/logo")
    assert_problem(missing, 404, "NOT_FOUND")
    assert_no_internal_fields(missing.json())


def test_logo_rules(api, tech_admin, company):
    client = api(tech_admin)

    def post(f):
        return client.post(url(company, "settings/logo"), {"file": f}, format="multipart")

    assert_problem(post(upload("big.png", PNG + b"\x00" * (1024 * 1024))), 413, "FILE_TOO_LARGE")
    assert_problem(post(upload("logo.gif", b"GIF89a" + b"\x00" * 20)), 400, "FILE_TYPE_NOT_ALLOWED")
    assert_problem(post(upload("logo.png", JPG)), 400, "FILE_CONTENT_MISMATCH")
    assert_problem(post(upload("logo.pdf", b"%PDF-1.4 x")), 400, "FILE_TYPE_NOT_ALLOWED")
    r = client.post(url(company, "settings/logo"), {}, format="multipart")
    assert r.status_code == 400


def test_public_logo_unknown_company_404(anon_api):
    assert_problem(anon_api.get("/api/v1/public/companies/nope/logo"), 404, "NOT_FOUND")


def test_logo_visible_to_members_through_document_endpoint(api, tech_admin, hr_admin, company):
    r = api(tech_admin).post(
        url(company, "settings/logo"), {"file": upload("logo.png", PNG)}, format="multipart"
    )
    assert r.status_code == 200
    from core.models import Document

    doc = Document.objects.get(owner_type="company.logo")
    assert api(hr_admin).get(url(company, f"documents/{doc.id}/view")).status_code == 200
    assert api(hr_admin).get(url(company, f"documents/{doc.id}/download")).status_code == 403


# --- permissions ---

COMPANY_ENDPOINTS = [
    ("get", "settings"),
    ("patch", "settings"),
    ("post", "settings/logo"),
    ("get", "allowed-domains"),
    ("put", "allowed-domains"),
    ("get", "allowed-origins"),
    ("put", "allowed-origins"),
]
BODIES = {
    "settings": {"name": "Same Name Co"},
    "allowed-domains": {"domains": ["vdtc.co.in"]},
    "allowed-origins": {"origins": ["https://vdtc.co.in"]},
}


@pytest.mark.parametrize(("method", "tail"), COMPANY_ENDPOINTS)
def test_permission_matrix(
    method, tail, tech_admin, hr_admin, recruiter, hiring_manager, panel_user, company
):
    body = BODIES.get(tail)
    assert_permission_matrix(
        url(company, tail),
        method,
        allowed=[tech_admin],
        denied=[hr_admin, recruiter, hiring_manager, panel_user],
        data_factory=(lambda u: body) if body else None,
    )


@pytest.mark.parametrize(("method", "tail"), COMPANY_ENDPOINTS)
def test_other_company_denied(method, tail, api, outsider, company):
    assert_other_company_denied(api(outsider), method, url(company, tail), BODIES.get(tail))


def test_unauthenticated_is_401(anon_api, company):
    assert anon_api.get(url(company, "settings")).status_code == 401
