"""C3 isolation sweep (U24): every company URL of the W2 apps, enumerated from the resolver.

* The ``outsider`` (hr_admin of another company) gets 403 COMPANY_ACCESS_DENIED or 404 NOT_FOUND on
  every method of every route, never a 2xx.
* Ids of company B used under company A's URL (by an hr_admin of A) give 404.

A new W2 company route fails the sweep until its ids are mapped in ``param_value`` below.
"""

from __future__ import annotations

import uuid

import pytest

from apps.applications.factories import TagFactory
from apps.applications.pipeline import build_full_pipeline
from apps.assessments.factories import make_document
from apps.assessments.models import AssessmentFile
from apps.forms.factories import FormTemplateFactory
from tests.integration.route_spec import iter_routes, load_specs
from tests.integration.w2.helpers import pdf_bytes

pytestmark = pytest.mark.django_db

W2_MODULES = (
    "apps.requisitions.",
    "apps.jobs.",
    "apps.forms.",
    "apps.documents.",
    "apps.assessments.",
    "apps.offers.",
    "apps.applications.",
    "apps.messaging.",
)


def w2_company_routes():
    return [
        r
        for r in iter_routes()
        if r.pattern.startswith("api/v1/c/<slug:company>/") and r.view_module.startswith(W2_MODULES)
    ]


class World:
    """Real ids of one company, built through the owners' factories."""

    def __init__(self, company, *, extra_file: bool = True):
        p = build_full_pipeline("offer", company=company)
        self.company = company
        self.p = p
        self.requisition_id = p.job.requisition_id
        self.job_id = p.job.pk
        self.application_id = p.application.pk
        self.offer_template_id = p.offer_template.pk
        self.form_template_id = FormTemplateFactory(company=company).pk
        from apps.documents.factories import ChecklistTemplateFactory

        self.checklist_template_id = ChecklistTemplateFactory(company=company).pk
        self.tag_id = TagFactory(company=company, name=f"u24-iso-{uuid.uuid4().hex[:6]}").pk
        self.file_id = None
        if extra_file:
            afile = AssessmentFile.objects.create(
                assessment=p.assessment,
                label="U24-ISO",
                kind="paper",
                document=make_document(company, owner_type="assessments.file", data=pdf_bytes()),
            )
            self.file_id = afile.pk


def param_value(route, name: str, world: World):
    """The id a route's placeholder should carry, for ``world``'s company."""
    if name == "company":
        return world.company.slug
    if name == "subject_type":
        return "application"
    if name == "email_type":
        return "otp_code"
    if name == "file_id":
        return world.file_id or uuid.uuid4()
    if name == "tag_id":
        return world.tag_id
    if name == "job_id":
        return world.job_id
    if name == "template_id":
        return (
            world.checklist_template_id
            if route.name.startswith("documents:")
            else world.form_template_id
        )
    if name == "id":
        name_ = route.name
        if name_.startswith("requisition"):
            return world.requisition_id
        if name_.startswith("jobs:"):
            return world.job_id
        if name_.startswith("offers:"):
            return world.offer_template_id
        if name_.startswith("applications:") or name_.startswith("messaging:application"):
            return world.application_id
        if name_.startswith("messaging:message"):
            return uuid.uuid4()  # no outbound message row is built here; see notes
        if name_.startswith("forms:"):
            return world.form_template_id
        if name_.startswith("documents:"):
            return world.checklist_template_id
        return world.application_id
    raise KeyError(f"no id mapping for <{name}> in {route.name}; add it to param_value")


def url_for(route, world: World) -> str:
    values = {p: param_value(route, p, world) for p in route.params}
    return route.url(**values)


ROUTES = w2_company_routes()
ROUTE_IDS = [f"{r.name}:{m}" for r in ROUTES for m in r.methods]


def test_the_sweep_enumerates_the_w2_company_routes():
    names = {r.name for r in ROUTES}
    assert {"requisitions", "jobs:job-list", "applications:applications", "forms:draft",
            "documents:job-checklist", "assessments:assessment", "offers:templates",
            "messaging:templates"} <= names  # fmt: skip
    assert len(ROUTES) >= 60


@pytest.fixture
def world_a(company):
    return World(company)


@pytest.fixture
def world_b(other_company):
    return World(other_company)


def _hr_admin_permissions() -> set[str]:
    from core.permissions import registry

    return set(registry.ROLE_BUNDLES["hr_admin"])


def send(client, method: str, url: str):
    call = getattr(client, method.lower())
    if method in ("GET", "DELETE"):
        return call(url)
    return call(url, {}, format="json")


@pytest.mark.parametrize("route", ROUTES, ids=lambda r: r.name)
def test_the_outsider_never_gets_a_success(outsider, world_a, route):
    from core.testing.clients import client_for

    client = client_for(outsider)
    for method in route.methods:
        resp = send(client, method, url_for(route, world_a))
        assert resp.status_code in (403, 404), (
            f"{method} {route.name}: {resp.status_code} {resp.content[:200]!r}"
        )
        assert resp.json().get("code") in {"COMPANY_ACCESS_DENIED", "NOT_FOUND"}


@pytest.mark.parametrize("route", ROUTES, ids=lambda r: r.name)
def test_company_b_ids_under_company_a_are_404(hr_admin, world_a, world_b, route):
    """An hr_admin of A reaches A's company URL with B's ids: each row is another company's, so 404."""
    from core.testing.clients import client_for

    if "<uuid:" not in route.pattern:
        # no row id in the path: routes keyed by a catalogue slug (email_type) or by nothing at all
        pytest.skip("no company-owned row id in this route")
    client = client_for(hr_admin)
    values = {p: param_value(route, p, world_b) for p in route.params}
    values["company"] = world_a.company.slug  # the URL is company A's; the ids are B's
    url = route.url(**values)
    held = _hr_admin_permissions()
    needs = {s.permission for _m, s in load_specs() if s.name == route.name and s.permission}
    for method in route.methods:
        resp = send(client, method, url)
        if needs and not needs & held:
            # the role does not hold the key (U27: offers.release is the hiring manager's): refused
            # before any lookup, which is the stronger answer
            assert resp.status_code == 403, f"{method} {route.name}: {resp.status_code}"
            continue
        assert resp.status_code == 404, (
            f"{method} {route.name} with B ids under A: {resp.status_code} {resp.content[:200]!r}"
        )
