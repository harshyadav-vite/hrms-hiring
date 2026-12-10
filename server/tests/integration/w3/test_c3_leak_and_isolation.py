"""C3 public leak and company isolation sweep for the W3 apps (U28).

* Public: every W3 public URL (candidates, interviews, documents), called on a fully populated
  application with a trusted browser (status token plus device cookie). Every JSON body passes
  ``assert_no_internal_fields``, and no marker that only an internal screen may show appears in any
  public response.
* Company: every W3 company URL (blacklist, interviews, documents, stages, search, and the applications
  extra other-applications) is called as ``outsider`` with ids of ``company``, and with ids of
  ``other_company`` under ``company``'s URL by an HR admin of ``company``. Never a 2xx.
* Search never returns another company's rows; the cross-company history (G02) shows only the AS-04
  fields.

A W3 route added later fails the sweep until its ids are mapped in ``param_value``.
"""

from __future__ import annotations

import uuid

import pytest

from apps.applications.factories import ApplicationTagFactory, NoteFactory, TagFactory
from apps.applications.pipeline import build_full_pipeline
from apps.blacklist.factories import BlacklistEntryFactory
from apps.candidates import access
from apps.candidates.status_links import status_link_for
from apps.documents.models import ChecklistTemplate, DocumentRequest, DocumentSubmission
from apps.stages.models import PipelineStage, StageTemplate
from core.testing.asserts import assert_no_internal_fields
from core.testing.clients import anonymous_client, client_for
from tests.integration.route_spec import iter_routes
from tests.integration.w3.helpers import base, ok

pytestmark = pytest.mark.django_db

W3_MODULES = (
    "apps.candidates.",
    "apps.interviews.",
    "apps.documents.",
    "apps.blacklist.",
    "apps.stages.",
    "apps.search.",
)
MARKERS = [
    "U28-INTERNAL-NOTE",
    "U28-TAG-NAME",
    "U28-KNOCKOUT-REASON",
    "U28-TEST-INSTRUCTIONS",
    "7654321",  # requisition budget min
    "7654399",  # requisition budget max
]
EXPECTED_PUBLIC = {
    "candidates:otp-send",
    "candidates:otp-verify",
    "candidates:public-company",
    "candidates:public-jobs",
    "candidates:public-job",
    "candidates:apply-upload",
    "candidates:apply-submit",
    "candidates:status",
    "candidates:status-withdraw",
    "candidates:status-otp-send",
    "candidates:status-otp-verify",
    "interviews:public-ics",
    "interviews:public-confirm",
    "interviews:public-decline",
    "documents:public-section",
    "documents:public-upload",
    "documents:public-value",
    "documents:public-remove-file",
    "documents:public-file",
    "documents:public-submit",
}
AS04_KEYS = {"companyName", "companySlug", "jobTitle", "number", "stageLabel", "appliedAt"}


# --- fixtures ---------------------------------------------------------------------------------------


@pytest.fixture
def populated(company):
    """A fully populated application: offer stage, an interview with a qualified decision (score and
    note), a document request, an assessment, a salary, a requisition budget, a note and a tag."""
    p = build_full_pipeline("offer", company=company)
    req = p.job.requisition
    req.budget_min, req.budget_max = 7654321, 7654399
    req.save(update_fields=["budget_min", "budget_max"])
    p.assessment.instructions = "U28-TEST-INSTRUCTIONS"
    p.assessment.save(update_fields=["instructions"])
    app = p.application
    app.knockout_flags = [{"question": "qnotice1", "reason": "U28-KNOCKOUT-REASON"}]
    app.save(update_fields=["knockout_flags"])
    NoteFactory(application=app, body="U28-INTERNAL-NOTE")
    ApplicationTagFactory(application=app, tag=TagFactory(company=company, name="U28-TAG-NAME"))
    # The offer pipeline already holds the one root decision of the interview (with a score);
    # decisions are append-only, so no second one is added.
    p.token = status_link_for(app).rsplit("/status/", 1)[1]
    return p


def trusted_browser(p):
    browser = anonymous_client()
    browser.cookies[access.DEVICE_COOKIE] = access.issue_device(p.candidate.email_hash)
    return browser


@pytest.fixture
def world_a(company, populated):
    return populated


@pytest.fixture
def world_b(other_company):
    return build_full_pipeline("offer", company=other_company)


# --- public sweep ----------------------------------------------------------------------------------


def public_routes():
    return [
        r
        for r in iter_routes()
        if r.pattern.startswith("api/v1/public/") and r.view_module.startswith(W3_MODULES)
    ]


def test_every_w3_public_route_is_in_the_sweep():
    assert {r.name for r in public_routes()} == EXPECTED_PUBLIC


def public_probes(p) -> dict[str, tuple[str, str, dict | None]]:
    status = f"/api/v1/public/applications/{p.token}"
    job = p.job
    interview = str(p.interview.pk) if p.interview is not None else str(uuid.uuid4())
    return {
        "candidates:status": ("get", status, None),
        "candidates:status-withdraw": ("post", f"{status}/withdraw", {}),
        "candidates:status-otp-send": ("post", f"{status}/otp/send", {}),
        "candidates:status-otp-verify": ("post", f"{status}/otp/verify", {"code": "000000"}),
        "candidates:otp-send": (
            "post",
            "/api/v1/public/otp/send",
            {"purpose": "apply", "email": p.candidate.email, "jobId": str(job.pk)},
        ),
        "candidates:otp-verify": (
            "post",
            "/api/v1/public/otp/verify",
            {
                "purpose": "apply",
                "email": p.candidate.email,
                "jobId": str(job.pk),
                "code": "000000",
            },
        ),
        "candidates:public-company": ("get", f"/api/v1/public/companies/{p.company.slug}", None),
        "candidates:public-jobs": ("get", f"/api/v1/public/companies/{p.company.slug}/jobs", None),
        "candidates:public-job": (
            "get",
            f"/api/v1/public/companies/{p.company.slug}/jobs/{job.slug}",
            None,
        ),
        "candidates:apply-upload": ("post", f"/api/v1/public/jobs/{job.pk}/uploads", {}),
        "candidates:apply-submit": ("post", f"/api/v1/public/jobs/{job.pk}/apply", {}),
        "interviews:public-ics": ("get", f"{status}/interviews/{interview}/ics", None),
        "interviews:public-confirm": ("post", f"{status}/interviews/{interview}/confirm", {}),
        "interviews:public-decline": (
            "post",
            f"{status}/interviews/{interview}/decline",
            {"reason": "Not available"},
        ),
        "documents:public-section": ("get", f"{status}/documents", None),
        "documents:public-upload": ("post", f"{status}/documents/uploads", {}),
        "documents:public-value": ("post", f"{status}/documents/items/qpancard/value", {}),
        "documents:public-remove-file": (
            "post",
            f"{status}/documents/items/qpancard/remove-file",
            {},
        ),
        "documents:public-file": ("get", f"{status}/documents/files/{uuid.uuid4()}", None),
        "documents:public-submit": ("post", f"{status}/documents/submit", {}),
    }


@pytest.mark.parametrize("name", sorted(EXPECTED_PUBLIC))
def test_public_w3_response_is_clean_on_a_populated_application(populated, name):
    method, url, body = public_probes(populated)[name]
    browser = (
        trusted_browser(populated)
        if name.startswith(("candidates:status", "interviews", "documents"))
        else anonymous_client()
    )
    resp = (
        getattr(browser, method)(url, body, format="json")
        if body is not None
        else getattr(browser, method)(url)
    )
    assert resp.status_code < 500, (name, resp.content[:300])
    if "json" in resp["Content-Type"]:
        assert_no_internal_fields(resp.json())
    text = resp.content.decode("utf-8", "replace")
    for marker in MARKERS:
        assert marker not in text, f"{marker} leaked by {name}"


def test_the_populated_status_page_answers_200_and_is_clean(populated):
    browser = trusted_browser(populated)
    page = browser.get(f"/api/v1/public/applications/{populated.token}")
    assert page.status_code == 200, page.content[:200]
    assert_no_internal_fields(page.json())
    assert "documents" in page.json()["sections"], "the populated documents section is on the page"


# --- company sweep ---------------------------------------------------------------------------------


def company_routes():
    return [
        r
        for r in iter_routes()
        if r.pattern.startswith("api/v1/c/<slug:company>/")
        and (
            r.view_module.startswith(W3_MODULES[1:])
            or r.name == "applications:application-other-applications"
        )
    ]


ROUTES = company_routes()
ROUTE_IDS = [r.name for r in ROUTES]


def _blacklist_entry():
    return BlacklistEntryFactory(email=f"u28-{uuid.uuid4().hex[:10]}@example.test").pk


def param_value(route, name: str, world):
    """The id a W3 route's placeholder carries, for ``world``'s company. Read from the database."""
    if name == "company":
        return world.company.slug
    if name == "job_id":
        return world.job.pk
    if name == "template_id":
        return _checklist_template(world)
    if name == "id":
        n = route.name
        if n.startswith("blacklist:"):
            return _blacklist_entry()
        if n == "interviews:batch":  # U25: interview-batches/<id>
            batch_id = world.interview.batch_id if world.interview is not None else None
            return batch_id or uuid.uuid4()
        if n.startswith("interviews:interview") and "application" not in n:
            return world.interview.pk if world.interview is not None else uuid.uuid4()
        if n.startswith("interviews:application") or n.startswith("applications:application-other"):
            return world.application.pk
        if n.startswith("documents:item-"):
            sub = DocumentSubmission.objects.filter(request__application=world.application).first()
            return sub.pk if sub else uuid.uuid4()
        if n.startswith("documents:request-return") or n.startswith("documents:request-cancel"):
            req = DocumentRequest.objects.filter(application=world.application).first()
            return req.pk if req else uuid.uuid4()
        if n.startswith(
            ("documents:eligibility", "documents:request-create", "documents:request-current")
        ):
            return world.application.pk
        if n.startswith("documents:checklist-template"):
            return _checklist_template(world)
        if n.startswith("stages:stage"):
            return _stage_id(world)
        if n.startswith("stages:template"):
            return _stage_template(world)
        if n.startswith("stages:job-"):
            return world.job.pk
    raise KeyError(f"no id mapping for <{name}> in {route.name}; add it to param_value")


def _checklist_template(world):
    template = ChecklistTemplate.objects.filter(company=world.company).first()
    if template is None:
        from apps.documents.factories import ChecklistTemplateFactory

        template = ChecklistTemplateFactory(company=world.company)
    return template.pk


def _stage_id(world):
    stage = PipelineStage.objects.filter(company=world.company).first()
    if stage is None:
        from apps.stages.factories import PipelineStageFactory

        stage = PipelineStageFactory(company=world.company)
    return stage.pk


def _stage_template(world):
    template = StageTemplate.objects.filter(company=world.company).first()
    if template is None:
        from apps.stages.factories import StageTemplateFactory

        template = StageTemplateFactory(company=world.company)
    return template.pk


def url_for(route, world) -> str:
    return route.url(**{name: param_value(route, name, world) for name in route.params})


def _send(client, method: str, url: str):
    if method in ("GET", "DELETE"):
        return getattr(client, method.lower())(url)
    return getattr(client, method.lower())(url, {}, format="json")


@pytest.mark.parametrize("route", ROUTES, ids=ROUTE_IDS)
def test_the_outsider_never_gets_a_success_on_a_w3_route(outsider, world_a, route):
    client = client_for(outsider)
    for method in route.methods:
        resp = _send(client, method, url_for(route, world_a))
        assert resp.status_code in (403, 404), (
            f"{method} {route.name}: {resp.status_code} {resp.content[:200]!r}"
        )
        assert resp.json().get("code") in {"COMPANY_ACCESS_DENIED", "NOT_FOUND"}


@pytest.mark.parametrize("route", ROUTES, ids=ROUTE_IDS)
def test_company_b_ids_under_company_a_never_succeed(hr_admin, world_a, world_b, route):
    """An HR admin of A reaches A's URL with B's ids. The rows are another company's: never 2xx."""
    if "<uuid:" not in route.pattern:
        pytest.skip("no company-owned row id in this route")
    if route.name.startswith("blacklist:"):
        pytest.skip(
            "blacklist entries are global by design (K01, route spec global_object); U19 tests"
        )
    client = client_for(hr_admin)
    values = {name: param_value(route, name, world_b) for name in route.params}
    values["company"] = world_a.company.slug
    url = route.url(**values)
    for method in route.methods:
        resp = _send(client, method, url)
        # A body that fails validation answers 400 before the row is looked up; it still must not
        # succeed, and it must not describe the other company's row.
        assert resp.status_code in (400, 403, 404), (
            f"{method} {route.name} with B ids under A: {resp.status_code} {resp.content[:200]!r}"
        )
        assert world_b.company.name not in resp.content.decode("utf-8", "replace")


def test_the_sweep_enumerates_the_w3_company_routes():
    names = {r.name for r in ROUTES}
    assert {
        "blacklist:list",
        "interviews:interviews",
        "interviews:bulk-schedule",
        "documents:job-checklist",
        "stages:stages",
        "search:search",
        "applications:application-other-applications",
    } <= names
    assert len(ROUTES) >= 25


# --- search and history isolation ----------------------------------------------------------------


def test_search_never_returns_another_companys_rows(api, hr_admin, company, world_a, world_b):
    """The other company's candidate carries a unique name; a search from ``company`` never finds it,
    and the other company's own search does (so the probe really searches)."""
    world_b.candidate.full_name = "Zedname Outsider U28"
    world_b.candidate.save(update_fields=["full_name"])

    own_company = ok(api(hr_admin).get(f"{base(company)}/search", {"search": "Zedname"}))
    assert "Zedname" not in str(own_company)

    other_hr = api(world_b.hr)
    found = ok(other_hr.get(f"{base(world_b.company)}/search", {"search": "Zedname"}))
    assert "Zedname" in str(found), "the probe does search: the other company finds its own row"


def test_g02_cross_company_history_shows_only_the_as04_fields(
    api, hr_admin, company, other_company, world_a, world_b
):
    """G02: the same candidate applied elsewhere. Company A's staff see that application through the
    AS-04 fields only: no id, no answers, no scores, no notes."""
    # one candidate, two companies: the dedupe key of a one-application job is the candidate, so
    # clear it for the other company's application (the constraint allows NULL)
    world_b.application.candidate = world_a.candidate
    world_b.application.dedupe_key = None
    world_b.application.save(update_fields=["candidate", "dedupe_key"])
    body = ok(
        api(hr_admin).get(
            f"{base(company)}/applications/{world_a.application.pk}/other-applications"
        )
    )
    rows = body["results"]
    assert rows, "the other company's application is listed"
    for row in rows:
        assert set(row) <= AS04_KEYS, f"unexpected keys {set(row) - AS04_KEYS}"
        assert "id" not in row
    assert_no_internal_fields(body)
