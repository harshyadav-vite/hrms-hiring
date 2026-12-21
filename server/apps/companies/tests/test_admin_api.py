"""Admin area: list, availability check and create a company (U41 C3)."""

import hashlib

import pytest
from django.core.cache import cache

from apps.accounts.models import CompanyMembership
from apps.companies.models import Company
from apps.companies.services import create_company as create_svc
from apps.masters.models import Department, EmploymentType, Location, RejectionReason
from apps.messaging.models import EmailTemplate
from apps.messaging.services.templates import seed_templates
from apps.offers import services as offer_services
from apps.offers.models import OfferTemplate
from apps.stages.models import PipelineStage, StageTemplate
from core import storage
from core.middleware import PUBLIC_ORIGINS_CACHE_KEY, public_origins
from core.models import Document, DocumentBlob, Event
from core.testing.asserts import assert_event, assert_permission_matrix, assert_problem

pytestmark = pytest.mark.django_db

URL = "/api/v1/admin/companies"


def payload(**over):
    body = {
        "name": "Newco Pvt. Ltd.",
        "legalName": "Newco Private Limited",
        "slug": "newco",
        "code": "NEWCO",
        "address": "1 Main Road, Pune",
        "allowedEmailDomains": ["newco.in"],
        "allowedOrigins": ["https://newco.in", "https://www.newco.in"],
    }
    body.update(over)
    return body


@pytest.fixture
def newco_body():
    return payload()


# --- who may (BFLA) ----------------------------------------------------------------------------


def test_only_the_technical_admin_may_use_the_companies_api(
    tech_admin, hr_admin, recruiter, hiring_manager, panel_user, outsider
):
    denied = [hr_admin, recruiter, hiring_manager, panel_user, outsider]
    assert_permission_matrix(URL, "get", allowed=[tech_admin], denied=denied)
    assert_permission_matrix(
        URL, "post", allowed=[tech_admin], denied=denied, data_factory=lambda u: payload()
    )
    assert_permission_matrix(f"{URL}/check?slug=abc", "get", allowed=[tech_admin], denied=denied)


def test_a_refused_caller_creates_nothing(api, hr_admin, company):
    resp = api(hr_admin).post(URL, payload())
    assert resp.status_code == 403
    assert not Company.objects.filter(slug="newco").exists()
    assert not Event.objects.filter(event_type="companies.company.created").exists()


def test_anonymous_is_401(anon_api):
    assert anon_api.get(URL).status_code == 401
    assert anon_api.post(URL, payload()).status_code == 401


def test_the_key_is_held_by_no_role_only_the_technical_admin():
    from core.permissions import registry

    for role in registry.ROLE_BUNDLES:
        assert "companies.create" not in registry.ROLE_BUNDLES[role]
    assert "companies.create" in registry.PERMISSION_KEYS


# --- list ----------------------------------------------------------------------------------------


def test_list_shows_every_company_with_setup_progress_and_counts(
    api, tech_admin, company, other_company, hr_admin
):
    Company.objects.filter(pk=other_company.pk).update(status="inactive")
    body = api(tech_admin).get(URL).json()
    rows = {r["slug"]: r for r in body["results"]}
    assert set(rows) == {"vdtc", "vite"}
    assert rows["vite"]["status"] == "inactive"
    assert rows["vdtc"]["peopleCount"] == 1  # the hr_admin
    assert rows["vdtc"]["openJobs"] == 0
    assert set(rows["vdtc"]["setup"]) == {"smtpOk", "domainsOk", "senderOk", "complete"}
    assert rows["vdtc"]["setup"]["domainsOk"] is True
    flat = str(body)
    assert "password" not in flat.lower() and "smtp_password" not in flat


def test_list_filters_and_searches(api, tech_admin, company, other_company):
    Company.objects.filter(pk=other_company.pk).update(status="inactive")
    client = api(tech_admin)
    only_active = client.get(f"{URL}?status=active").json()["results"]
    assert [r["slug"] for r in only_active] == ["vdtc"]
    found = client.get(f"{URL}?search=vite").json()["results"]
    assert [r["slug"] for r in found] == ["vite"]


def test_open_jobs_counts_only_published_jobs(api, tech_admin, company):
    from apps.jobs.factories import JobPostFactory

    JobPostFactory(company=company, state="published")
    JobPostFactory(company=company, state="paused")
    JobPostFactory(company=company, state="draft")
    row = api(tech_admin).get(URL).json()["results"][0]
    assert row["openJobs"] == 1


# --- availability check --------------------------------------------------------------------------


def test_check_reports_free_taken_reserved_and_invalid(api, tech_admin, company):
    client = api(tech_admin)
    free = client.get(f"{URL}/check?slug=newco&code=newco").json()
    assert free["slug"] == {"value": "newco", "valid": True, "available": True}
    assert free["code"]["value"] == "NEWCO" and free["code"]["available"] is True
    taken = client.get(f"{URL}/check?slug=VDTC&code=vdtc").json()
    assert taken["slug"]["reason"] == "taken" and taken["slug"]["available"] is False
    assert taken["code"]["reason"] == "taken"
    reserved = client.get(f"{URL}/check?slug=admin").json()["slug"]
    assert reserved["reason"] == "reserved" and reserved["available"] is False
    for bad in ("a", "1abc", "has space", "trailing-", "x" * 60, "under_score"):
        entry = client.get(f"{URL}/check", {"slug": bad}).json()["slug"]
        assert entry["valid"] is False and entry["available"] is False, bad
    bad_code = client.get(f"{URL}/check?code=1AB").json()["code"]
    assert bad_code["valid"] is False and bad_code["reason"] == "invalid"
    assert "code" not in client.get(f"{URL}/check?slug=abc").json()


def test_check_needs_something_to_check(api, tech_admin):
    assert api(tech_admin).get(f"{URL}/check").status_code == 400


def test_an_inactive_company_still_holds_its_slug_and_code(api, tech_admin, other_company):
    Company.objects.filter(pk=other_company.pk).update(status="inactive")
    entry = api(tech_admin).get(f"{URL}/check?slug=vite&code=VITE").json()
    assert entry["slug"]["reason"] == "taken" and entry["code"]["reason"] == "taken"


# --- create: the plain case ----------------------------------------------------------------------


def test_create_makes_an_initialised_company(api, tech_admin, newco_body):
    resp = api(tech_admin).post(URL, newco_body)
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert body["slug"] == "newco" and body["code"] == "NEWCO" and body["status"] == "active"
    assert body["setup"]["complete"] is False and body["peopleCount"] == 0
    assert body["warnings"] == ["NO_HR_ADMIN"]
    company = Company.objects.get(slug="newco")
    assert company.setup_complete is False and company.status == "active"
    assert company.allowed_email_domains == ["newco.in"]
    assert company.allowed_origins == ["https://newco.in", "https://www.newco.in"]
    assert company.brand_tokens["primary"] == "#1B2A4A"  # the default (VDTC) look
    assert company.created_by == tech_admin
    # Fresh defaults of every app, all owned by the new company.
    assert EmploymentType.objects.filter(company=company).count() == 6
    assert RejectionReason.objects.filter(company=company).exists()
    assert not Department.objects.filter(company=company).exists()
    assert EmailTemplate.objects.filter(company=company).count() == 10
    assert OfferTemplate.objects.filter(company=company, is_draft_seed=True).count() == 1
    assert not PipelineStage.objects.filter(company=company).exists()
    assert body["initialised"]["masters"]["employment-types"]["created"] == 6
    assert_event("companies.company.created", subject=company)
    event = Event.objects.get(event_type="companies.company.created")
    assert event.actor == tech_admin and event.ip  # who and from where
    assert event.payload["after"]["slug"] == "newco"
    assert Event.objects.filter(event_type="companies.company.initialised").count() == 1


def test_the_technical_admin_sees_the_new_company_at_once(api, tech_admin, newco_body):
    client = api(tech_admin)
    client.post(URL, newco_body)
    me = client.get("/api/v1/me").json()
    assert "newco" in {c["slug"] for c in me["companies"]}
    assert client.get("/api/v1/c/newco/setup-status").status_code == 200


def test_the_new_company_is_not_open_to_other_companys_staff(
    api, tech_admin, hr_admin, newco_body, company
):
    api(tech_admin).post(URL, newco_body)
    resp = api(hr_admin).get("/api/v1/c/newco/masters/departments")
    assert resp.status_code == 403 and resp.json()["code"] == "COMPANY_ACCESS_DENIED"


def test_inputs_are_normalised(api, tech_admin):
    body = payload(slug="  NewCo-2 ", code=" newco2 ", allowedEmailDomains=["NEWCO.in", "newco.in"])
    resp = api(tech_admin).post(URL, body)
    assert resp.status_code == 201, resp.content
    company = Company.objects.get(slug="newco-2")
    assert company.code == "NEWCO2" and company.allowed_email_domains == ["newco.in"]


def test_declaration_defaults_and_can_be_set(api, tech_admin):
    from apps.companies.models import DEFAULT_DECLARATION_TEXT

    api(tech_admin).post(URL, payload())
    assert Company.objects.get(slug="newco").declaration_text == DEFAULT_DECLARATION_TEXT
    api(tech_admin).post(
        URL, payload(slug="other1", code="OTHER1", declarationText="I confirm all of this is true.")
    )
    assert Company.objects.get(slug="other1").declaration_text == "I confirm all of this is true."


def test_mass_assignment_is_ignored(api, tech_admin):
    resp = api(tech_admin).post(
        URL,
        payload(status="inactive", setupComplete=True, id="11111111-1111-1111-1111-111111111111"),
    )
    assert resp.status_code == 201
    company = Company.objects.get(slug="newco")
    assert company.status == "active" and company.setup_complete is False
    assert str(company.pk) != "11111111-1111-1111-1111-111111111111"


# --- create: validation ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("over", "field"),
    [
        ({"name": ""}, "name"),
        ({"name": "x"}, "name"),
        ({"slug": "admin"}, "slug"),
        ({"slug": "careers"}, "slug"),
        ({"slug": "1abc"}, "slug"),
        ({"slug": "a"}, "slug"),
        ({"slug": "bad slug"}, "slug"),
        ({"slug": "../etc"}, "slug"),
        ({"slug": "ends-"}, "slug"),
        ({"code": "N"}, "code"),
        ({"code": "9ABC"}, "code"),
        ({"code": "AB-CD"}, "code"),
        ({"code": "A" * 17}, "code"),
        ({"allowedEmailDomains": ["*.newco.in"]}, "domains"),
        ({"allowedEmailDomains": ["not a domain"]}, "domains"),
        ({"allowedOrigins": ["http://newco.in"]}, "origins"),
        ({"allowedOrigins": ["https://newco.in/path"]}, "origins"),
        ({"declarationText": "short"}, "declarationText"),
    ],
)
def test_invalid_details_are_refused_and_create_nothing(api, tech_admin, over, field):
    resp = api(tech_admin).post(URL, payload(**over))
    body = assert_problem(resp, 400, "VALIDATION_ERROR")
    assert field in body["fieldErrors"]
    assert not Company.objects.filter(slug="newco").exists()


def test_too_many_domains_and_members_are_refused(api, tech_admin):
    many = [f"d{i}.newco.in" for i in range(21)]
    assert api(tech_admin).post(URL, payload(allowedEmailDomains=many)).status_code == 400
    people = [{"userId": "11111111-1111-1111-1111-111111111111", "roles": ["hr_admin"]}] * 51
    assert api(tech_admin).post(URL, payload(members=people)).status_code == 400
    assert not Company.objects.filter(slug="newco").exists()


# --- create: uniqueness, replay, races -------------------------------------------------------------


def test_the_same_request_key_creates_one_company(api, tech_admin, newco_body):
    client = api(tech_admin)
    first = client.post(URL, newco_body, HTTP_IDEMPOTENCY_KEY="u41-same-key-0001")
    second = client.post(URL, newco_body, HTTP_IDEMPOTENCY_KEY="u41-same-key-0001")
    assert first.status_code == 201 and second.status_code == 201
    assert first.json()["id"] == second.json()["id"]
    assert Company.objects.filter(slug="newco").count() == 1
    assert Event.objects.filter(event_type="companies.company.created").count() == 1


def test_a_write_without_a_key_is_refused(api, tech_admin, newco_body):
    client = api(tech_admin)
    client.auto_key = False
    resp = client.post(URL, newco_body)
    assert_problem(resp, 400, "IDEMPOTENCY_KEY_REQUIRED")
    assert not Company.objects.filter(slug="newco").exists()


def test_a_second_create_with_a_new_key_is_a_conflict_not_a_duplicate(api, tech_admin, newco_body):
    client = api(tech_admin)
    assert client.post(URL, newco_body).status_code == 201
    resp = client.post(URL, newco_body)
    body = assert_problem(resp, 409, "CONFLICT")
    assert set(body["fieldErrors"]) == {"slug", "code"}
    assert Company.objects.filter(slug="newco").count() == 1


def test_a_taken_code_alone_is_a_conflict(api, tech_admin, company):
    resp = api(tech_admin).post(URL, payload(code="vdtc"))
    body = assert_problem(resp, 409, "CONFLICT")
    assert set(body["fieldErrors"]) == {"code"}


def test_a_lost_race_is_a_friendly_conflict(api, tech_admin, newco_body, monkeypatch):
    """Both admins passed the free check; the unique constraint decides (409, not 500)."""
    Company.objects.create(name="Racer", slug="newco", code="RACER")
    real = create_svc._taken
    calls = {"n": 0}

    def blind_first_time(slug, code):
        calls["n"] += 1
        return None if calls["n"] == 1 else real(slug, code)

    monkeypatch.setattr(create_svc, "_taken", blind_first_time)
    resp = api(tech_admin).post(URL, newco_body)
    body = assert_problem(resp, 409, "CONFLICT")
    assert "slug" in body["fieldErrors"]
    assert Company.objects.filter(slug="newco").count() == 1


# --- create: all or nothing ------------------------------------------------------------------------


def test_a_failure_in_a_later_step_leaves_no_company_behind(api, tech_admin, company, make_user):
    """The company row, its events and the already-created defaults all roll back together."""
    resp = api(tech_admin).post(
        URL,
        payload(
            masters=[{"kind": "employment-types", "mode": "standard"}],
            members=[{"userId": "11111111-1111-1111-1111-111111111111", "roles": ["hr_admin"]}],
        ),
    )
    body = assert_problem(resp, 400, "VALIDATION_ERROR")
    assert "members.0.userId" in body["fieldErrors"]
    assert not Company.objects.filter(slug="newco").exists()
    assert not EmploymentType.objects.exclude(company=company).exists()
    assert not EmailTemplate.objects.exclude(company=company).exists()
    assert not OfferTemplate.objects.exclude(company=company).exists()
    assert not Event.objects.filter(event_type__startswith="companies.company.").exists()
    assert not Event.objects.filter(event_type__startswith="companies.init.").exists()


def test_a_bad_copy_source_rolls_back_too(api, tech_admin):
    resp = api(tech_admin).post(URL, payload(stages={"mode": "copy", "source": "no-such-company"}))
    body = assert_problem(resp, 400, "VALIDATION_ERROR")
    assert "stages.source" in body["fieldErrors"]
    assert not Company.objects.filter(slug="newco").exists()
    assert not EmailTemplate.objects.exists()


# --- create: copying from a company ----------------------------------------------------------------


@pytest.fixture
def rich_vdtc(company):
    Department.objects.create(company=company, name="Audit", code="AUD")
    Department.objects.create(company=company, name="Tax", code="TAX")
    Location.objects.create(company=company, name="Head office", code="HO")
    stage = PipelineStage.objects.create(company=company, name="Phone screen")
    template = StageTemplate.objects.create(company=company, name="Standard", is_default=True)
    from apps.stages.models import StageTemplateItem

    StageTemplateItem.objects.create(template=template, stage=stage, position=1)
    seed_templates(company)
    edited = EmailTemplate.objects.filter(company=company).first()
    edited.subject = "Edited at VDTC"
    edited.save()
    offer_services.seed_draft_template(company)
    data = b"\x89PNG\r\n\x1a\n-u41-logo"
    sha = hashlib.sha256(data).hexdigest()
    DocumentBlob.objects.create(sha256=sha, data=data, size_bytes=len(data))
    logo = Document.objects.create(
        company=company,
        owner_type="company.logo",
        owner_id=company.pk,
        kind="logo",
        original_filename="logo.png",
        content_type="image/png",
        size_bytes=len(data),
        sha256_id=sha,
    )
    Company.objects.filter(pk=company.pk).update(
        logo=logo,
        brand_tokens={
            "primary": "#112233",
            "accent": "#AABBCC",
            "headingFont": "Lato",
            "bodyFont": "Inter",
        },
    )
    return company


def test_a_rollback_after_files_were_copied_leaves_no_file_behind(api, tech_admin, rich_vdtc):
    """U61 (FOLLOWUPS U41): files live in the same database (Document + DocumentBlob), so the
    logo and offer-template copies written before a failing step vanish with the rollback; there
    is no separate store to clean."""
    before = (Document.objects.count(), DocumentBlob.objects.count())
    resp = api(tech_admin).post(
        URL,
        payload(
            branding={"source": "vdtc"},
            offerTemplates={"mode": "copy", "source": "vdtc"},
            members=[{"userId": "11111111-1111-1111-1111-111111111111", "roles": ["hr_admin"]}],
        ),
    )
    assert_problem(resp, 400, "VALIDATION_ERROR")
    assert (Document.objects.count(), DocumentBlob.objects.count()) == before
    assert not Company.objects.filter(slug="newco").exists()


def unique_violation():
    """What Django raises for a unique violation: IntegrityError caused by psycopg's error."""
    from django.db import IntegrityError
    from psycopg import errors

    error = IntegrityError("duplicate key value violates unique constraint")
    error.__cause__ = errors.UniqueViolation("duplicate key")
    return error


@pytest.mark.parametrize("step", ["add_first_people", "initialise_company"])
def test_a_constraint_race_in_a_later_step_is_a_409_and_rolls_back(
    api, tech_admin, rich_vdtc, newco_body, monkeypatch, step
):
    """U61: the is_default check-then-write and the masters bulk insert can lose a race; that is
    a 409 CONCURRENT_CHANGE (not 500), nothing is created, and a retry works."""
    real = getattr(create_svc, step)

    def lost_race(*args, **kwargs):
        real(*args, **kwargs)  # the work happened, then the constraint fired
        raise unique_violation()

    monkeypatch.setattr(create_svc, step, lost_race)
    before = Document.objects.count()
    client = api(tech_admin)
    body = dict(newco_body, branding={"source": "vdtc"})
    assert_problem(client.post(URL, body), 409, "CONCURRENT_CHANGE")
    assert not Company.objects.filter(slug="newco").exists()
    assert Document.objects.count() == before
    monkeypatch.setattr(create_svc, step, real)
    assert client.post(URL, body).status_code == 201


def test_another_integrity_error_is_not_called_a_lost_race(
    api, tech_admin, newco_body, monkeypatch
):
    """U61: only a unique violation is CONCURRENT_CHANGE; a check or foreign-key failure is re-raised
    and falls to the global handler's generic 409 CONFLICT, so it is not mistaken for a race."""
    from django.db import IntegrityError
    from psycopg import errors

    def broken(*args, **kwargs):
        error = IntegrityError("violates check constraint")
        error.__cause__ = errors.CheckViolation("check")
        raise error

    monkeypatch.setattr(create_svc, "add_first_people", broken)
    resp = api(tech_admin).post(URL, newco_body)
    assert_problem(resp, 409, "CONFLICT")
    assert not Company.objects.filter(slug="newco").exists()


def test_create_copying_everything_from_a_company(api, tech_admin, rich_vdtc):
    body = payload(
        branding={"source": "vdtc", "brandTokens": {"accent": "#00FF00"}},
        masters=[
            {"kind": "departments", "mode": "copy", "source": "vdtc"},
            {"kind": "locations", "mode": "copy", "source": "vdtc"},
            {"kind": "employment-types", "mode": "standard"},
            {"kind": "rejection-reasons", "mode": "empty"},
        ],
        stages={"mode": "copy", "source": "vdtc"},
        emailTemplates={"mode": "copy", "source": "vdtc"},
        offerTemplates={"mode": "copy", "source": "vdtc"},
    )
    resp = api(tech_admin).post(URL, body)
    assert resp.status_code == 201, resp.content
    new = Company.objects.get(slug="newco")
    assert {d.code for d in Department.objects.filter(company=new)} == {"AUD", "TAX"}
    assert Location.objects.filter(company=new).count() == 1
    assert not RejectionReason.objects.filter(company=new).exists()
    assert StageTemplate.objects.get(company=new, name="Standard").is_default
    assert EmailTemplate.objects.filter(company=new, subject="Edited at VDTC").exists()
    assert OfferTemplate.objects.filter(company=new).count() == 1
    # Branding: tokens copied, the explicit override wins, the logo is a new file of the new company.
    assert new.brand_tokens["primary"] == "#112233" and new.brand_tokens["accent"] == "#00FF00"
    assert new.brand_tokens["headingFont"] == "Lato"
    rich_vdtc.refresh_from_db()
    assert new.logo_id and new.logo.company_id == new.pk
    assert new.logo.pk != rich_vdtc.logo_id
    assert storage.read_bytes(new.logo) == storage.read_bytes(rich_vdtc.logo)
    # Nothing of the source changed.
    assert rich_vdtc.brand_tokens["accent"] == "#AABBCC"
    assert Department.objects.filter(company=rich_vdtc).count() == 2
    # Mail server settings and senders are never copied (each company sets its own up).
    assert not new.senders.exists()
    assert not hasattr(new, "smtp_config")


def test_branding_override_without_a_source_and_bad_colours(api, tech_admin):
    ok = api(tech_admin).post(URL, payload(branding={"brandTokens": {"primary": "#010203"}}))
    assert ok.status_code == 201
    assert Company.objects.get(slug="newco").brand_tokens["primary"] == "#010203"
    bad = api(tech_admin).post(
        URL, payload(slug="other2", code="OTHER2", branding={"brandTokens": {"primary": "red"}})
    )
    assert bad.status_code == 400
    assert not Company.objects.filter(slug="other2").exists()


def test_each_initialiser_can_be_switched_off(api, tech_admin):
    body = payload(
        masters=[
            {"kind": "employment-types", "mode": "empty"},
            {"kind": "rejection-reasons", "mode": "empty"},
        ],
        emailTemplates={"mode": "none"},
        offerTemplates={"mode": "none"},
        stages={"mode": "none"},
    )
    assert api(tech_admin).post(URL, body).status_code == 201
    new = Company.objects.get(slug="newco")
    assert not EmploymentType.objects.filter(company=new).exists()
    assert not EmailTemplate.objects.filter(company=new).exists()
    assert not OfferTemplate.objects.filter(company=new).exists()


def test_bad_master_choices_are_field_errors(api, tech_admin):
    resp = api(tech_admin).post(URL, payload(masters=[{"kind": "departments", "mode": "standard"}]))
    body = assert_problem(resp, 400, "VALIDATION_ERROR")
    assert "masters.0.mode" in body["fieldErrors"]


# --- create: first people ----------------------------------------------------------------------------


def test_first_people_get_their_roles_and_the_hr_admin_warning_goes(
    api, tech_admin, make_user, other_company
):
    hr = make_user(email="hr.new@newco.in")
    rec = make_user(email="rec.new@newco.in", company=other_company, roles=["recruiter"])
    body = payload(
        members=[
            {"userId": str(hr.pk), "roles": ["hr_admin", "recruiter"]},
            {"userId": str(rec.pk), "roles": ["recruiter"]},
        ]
    )
    resp = api(tech_admin).post(URL, body)
    assert resp.status_code == 201, resp.content
    assert resp.json()["warnings"] == [] and resp.json()["members"] == 2
    new = Company.objects.get(slug="newco")
    assert resp.json()["peopleCount"] == 2
    mine = CompanyMembership.objects.get(user=hr, company=new)
    assert mine.roles == ["hr_admin", "recruiter"] and mine.status == "active"
    assert mine.is_default is True  # their first company
    other = CompanyMembership.objects.get(user=rec, company=new)
    assert other.is_default is False  # they keep the default they had
    assert CompanyMembership.objects.get(user=rec, company=other_company).is_default is True
    assert_event("accounts.membership.granted", count=2)
    # The new HR admin really can work in the new company.
    assert api(hr).get("/api/v1/c/newco/masters/departments").status_code == 200
    assert api(hr).get("/api/v1/c/newco/setup-status").status_code == 200
    assert api(rec).get("/api/v1/c/newco/masters/departments").status_code == 200


@pytest.mark.parametrize(
    "member",
    [
        {"userId": "not-a-uuid", "roles": ["hr_admin"]},
        {"roles": []},
        {"roles": ["god"]},
    ],
)
def test_bad_people_are_refused_and_create_nothing(api, tech_admin, make_user, member):
    user = make_user(email="p@newco.in")
    resp = api(tech_admin).post(URL, payload(members=[{"userId": str(user.pk), **member}]))
    assert resp.status_code == 400, resp.content
    assert not Company.objects.filter(slug="newco").exists()


def test_a_person_listed_twice_or_an_inactive_user_is_refused(api, tech_admin, make_user):
    user = make_user(email="p@newco.in")
    twice = [{"userId": str(user.pk), "roles": ["hr_admin"]}] * 2
    assert api(tech_admin).post(URL, payload(members=twice)).status_code == 400
    user.status = "inactive"
    user.save()
    once = [{"userId": str(user.pk), "roles": ["hr_admin"]}]
    assert api(tech_admin).post(URL, payload(members=once)).status_code == 400
    assert not Company.objects.filter(slug="newco").exists()


# --- the browser origins of the new company work for its careers site -------------------------------


def test_the_new_companys_origins_are_allowed_after_commit(
    api, tech_admin, newco_body, django_capture_on_commit_callbacks
):
    cache.delete(PUBLIC_ORIGINS_CACHE_KEY)
    assert "https://newco.in" not in public_origins()
    with django_capture_on_commit_callbacks(execute=True):
        assert api(tech_admin).post(URL, newco_body).status_code == 201
    assert "https://newco.in" in public_origins()


# --- tenant isolation of an API-created company -----------------------------------------------------


def test_an_api_created_company_is_isolated_from_the_source_both_ways(
    api, tech_admin, make_user, rich_vdtc, hr_admin
):
    new_hr = make_user(email="hr.iso@newco.in")
    body = payload(
        masters=[{"kind": "departments", "mode": "copy", "source": "vdtc"}],
        members=[{"userId": str(new_hr.pk), "roles": ["hr_admin"]}],
    )
    assert api(tech_admin).post(URL, body).status_code == 201
    new = Company.objects.get(slug="newco")
    mine = api(new_hr).get("/api/v1/c/newco/masters/departments").json()["results"]
    theirs = api(hr_admin).get("/api/v1/c/vdtc/masters/departments").json()["results"]
    assert len(mine) == len(theirs) == 2
    assert not {r["id"] for r in mine} & {r["id"] for r in theirs}  # copies, not shared rows
    # Neither company's staff can reach the other company, by path or by row id.
    assert api(new_hr).get("/api/v1/c/vdtc/masters/departments").status_code == 403
    assert api(hr_admin).get("/api/v1/c/newco/masters/departments").status_code == 403
    own_row = Department.objects.filter(company=new).first()
    resp = api(hr_admin).get(f"/api/v1/c/vdtc/masters/departments/{own_row.pk}")
    assert resp.status_code == 404  # a row of the new company is invisible through vdtc's URL
    # Editing the copy never touches the source.
    api(new_hr).patch(
        f"/api/v1/c/newco/masters/departments/{own_row.pk}", {"name": "Renamed in newco"}
    )
    assert not Department.objects.filter(company=rich_vdtc, name="Renamed in newco").exists()


def test_create_copying_every_master_kind_reports_counts(api, tech_admin, company):
    from apps.companies.tests.test_initialisers import _fill
    from apps.masters.kinds import KINDS

    _fill(company)
    body = payload(masters=[{"kind": slug, "mode": "copy", "source": "vdtc"} for slug in KINDS])
    resp = api(tech_admin).post(URL, body)
    assert resp.status_code == 201, resp.content
    counts = resp.json()["initialised"]["masters"]
    assert set(counts) == set(KINDS)
    for slug, kind in KINDS.items():
        assert counts[slug]["created"] == 2 and counts[slug]["source"] == "vdtc", slug
        assert kind.model.objects.filter(company__slug="newco").count() == 2, slug
    assert counts["answer-lists"]["itemsCreated"] == 3
