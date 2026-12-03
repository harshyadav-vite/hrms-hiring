"""C2 (U18): company scoping, swept over every route that has a RouteSpec.

The cases come from ``route_spec.sweep_cases()`` (the route table of Django's resolver, joined with the
``route_specs.py`` files of the apps). A mounted route with no spec fails in test_route_coverage, and
its method is not swept here until a spec names it. For each company case and method:

* no token                       -> 401 NOT_AUTHENTICATED
* a member of company B only, calling company A's slug with company A's objects
                                 -> 403 COMPANY_ACCESS_DENIED, and no data in the body
* the same member on their own slug with company A's object ids (BOLA, object_scoped specs, except
  ``global_object`` ones, which have their own case below)
                                 -> never 2xx; 403 or 404 (NOT_FOUND where the role is held)
* an unknown company slug        -> 404 NOT_FOUND
* the technical admin            -> 200 on every GET
* membership removed mid-session -> the next call is 403 COMPANY_ACCESS_DENIED

Global cases: anonymous -> 401; a company HR admin and an outsider -> 403 FORBIDDEN on every
permission or technical-admin route; signed-in routes are open to a user with no company.
"""

from __future__ import annotations

import pytest

from apps.accounts.models import CompanyMembership
from core.testing.asserts import assert_other_company_denied
from tests.integration.route_spec import kwargs_for, sweep_cases, url_for

OPEN_TO_ANONYMOUS = {"signed_out", "public"}
SWEPT = [c for c in sweep_cases() if c.spec.access not in OPEN_TO_ANONYMOUS]
COMPANY = [c for c in SWEPT if c.route.is_company]
GLOBAL = [c for c in SWEPT if not c.route.is_company]
COMPANY_IDS = [c.id for c in COMPANY]
GLOBAL_IDS = [c.id for c in GLOBAL]
DETAIL = [c for c in COMPANY if c.spec.object_scoped and c.spec.global_object is None]
DETAIL_IDS = [c.id for c in DETAIL]
GLOBAL_OBJECT = [c for c in COMPANY if c.spec.global_object is not None]
GLOBAL_OBJECT_IDS = [c.id for c in GLOBAL_OBJECT]
GET_COMPANY = [c for c in COMPANY if c.method == "GET"]
GET_COMPANY_IDS = [c.id for c in GET_COMPANY]
OPEN_GLOBAL_GET = [c for c in GLOBAL if c.spec.access == "signed_in" and c.method == "GET"]
OPEN_GLOBAL_GET_IDS = [c.id for c in OPEN_GLOBAL_GET]
ADMIN_GLOBAL = [c for c in GLOBAL if c.spec.access in ("permission", "technical_admin")]
ADMIN_GLOBAL_IDS = [c.id for c in ADMIN_GLOBAL]
LEAK_MARKERS = (b"Audit", b"VDTC Careers", b"careers@vdtc.co.in")


def _body(case):
    if case.method in ("POST", "PUT", "PATCH"):
        return case.spec.body or {}
    return None


def _send(client, case, url, body=None):
    method = getattr(client, case.method.lower())
    if case.method in ("POST", "PUT", "PATCH"):
        return method(url, body if body is not None else {}, format="json")
    return method(url)


# --- inventory ------------------------------------------------------------------------------


def test_the_sweep_covers_the_company_endpoints():
    """A guard against the sweep silently shrinking: W1 alone has 65 company route/method pairs."""
    assert len(COMPANY) >= 65, f"only {len(COMPANY)} company route/method pairs are covered"


# --- 401 without a token --------------------------------------------------------------------


@pytest.mark.parametrize("case", COMPANY, ids=COMPANY_IDS)
def test_company_endpoints_refuse_anonymous_callers(anon_api, case, co_a):
    url = url_for(case, co_a)
    resp = _send(anon_api, case, url)
    assert resp.status_code == 401, f"{case.method} {url} -> {resp.status_code}"
    assert resp.json()["code"] == "NOT_AUTHENTICATED"


# --- another company's member: 403, no data -------------------------------------------------


@pytest.mark.parametrize("case", COMPANY, ids=COMPANY_IDS)
def test_a_member_of_company_b_is_refused_on_company_a(api, outsider, case, co_a):
    url = url_for(case, co_a)
    resp = _send(api(outsider), case, url, _body(case))
    assert resp.status_code == 403, f"{case.method} {url} -> {resp.status_code}"
    assert resp.json()["code"] == "COMPANY_ACCESS_DENIED"
    for marker in LEAK_MARKERS:
        assert marker not in resp.content


@pytest.mark.parametrize("case", COMPANY, ids=COMPANY_IDS)
def test_other_company_helper_agrees(api, outsider, case, co_a):
    """The shared assertion helper (CONTRACTS 4.25) gives the same verdict on every route."""
    url = url_for(case, co_a)
    assert_other_company_denied(api(outsider), case.method, url, _body(case))


# --- BOLA: company B's own slug with company A's object id ----------------------------------


@pytest.mark.parametrize("case", DETAIL, ids=DETAIL_IDS)
def test_company_a_objects_are_invisible_under_company_b(api, outsider, case, co_a, co_b):
    kwargs = kwargs_for(case.spec, co_a)  # company A's row, named under company B's slug
    url = url_for(case, co_a, slug=co_b.slug, kwargs=kwargs)
    resp = _send(api(outsider), case, url, _body(case))
    assert resp.status_code in (403, 404), f"{case.method} {url} -> {resp.status_code}"
    if resp.status_code == 404:
        assert resp.json()["code"] == "NOT_FOUND"
    else:
        assert resp.json()["code"] == "FORBIDDEN"  # the role is not held: no lookup happened
    for marker in LEAK_MARKERS:
        assert marker not in resp.content


# --- global objects (K01): visible from every company, reachable only with the key ----------------


@pytest.mark.parametrize("case", GLOBAL_OBJECT, ids=GLOBAL_OBJECT_IDS)
def test_a_global_object_is_reached_with_the_key_and_refused_without_it(
    api, make_user, outsider, case, co_a, co_b
):
    from core.permissions import registry

    kwargs = kwargs_for(case.spec, co_a)
    url = url_for(case, co_a, slug=co_b.slug, kwargs=kwargs)
    resp = _send(api(outsider), case, url, _body(case))
    # the row really exists and the key holder of company B reaches it: no 404 masking
    assert resp.status_code not in (401, 403, 404), f"{case.method} {url} -> {resp.status_code}"
    keyless = [r for r in registry.ROLES if case.spec.permission not in registry.ROLE_BUNDLES[r]]
    for role in keyless:
        user = make_user(company=co_b, roles=[role])
        refused = _send(api(user), case, url, _body(case))
        assert refused.status_code == 403, f"{role}: {case.method} {url} -> {refused.status_code}"
        assert refused.json()["code"] == "FORBIDDEN"


# --- unknown slug and the technical admin ----------------------------------------------------


@pytest.mark.parametrize("case", COMPANY, ids=COMPANY_IDS)
def test_an_unknown_company_slug_is_404(api, tech_admin, case, co_a):
    url = url_for(case, co_a, slug="no-such-company")
    resp = _send(api(tech_admin), case, url, _body(case))
    assert resp.status_code == 404, f"{case.method} {url} -> {resp.status_code}"
    assert resp.json()["code"] == "NOT_FOUND"


@pytest.mark.parametrize("case", GET_COMPANY, ids=GET_COMPANY_IDS)
def test_the_technical_admin_reads_every_company_get(api, tech_admin, case, co_a):
    url = url_for(case, co_a)
    resp = api(tech_admin).get(url)
    assert resp.status_code == 200, f"GET {url} -> {resp.status_code}: {resp.content[:200]!r}"


# --- membership removed mid-session ----------------------------------------------------------


def test_removing_membership_mid_session_refuses_the_next_call(api, hr_admin, co_a):
    client = api(hr_admin)
    url = f"/api/v1/c/{co_a.slug}/masters/departments"
    assert client.get(url).status_code == 200
    CompanyMembership.objects.filter(user=hr_admin, company=co_a).update(status="inactive")
    resp = client.get(url)
    assert resp.status_code == 403
    assert resp.json()["code"] == "COMPANY_ACCESS_DENIED"


# --- global routes ----------------------------------------------------------------------------


@pytest.mark.parametrize("case", GLOBAL, ids=GLOBAL_IDS)
def test_global_endpoints_refuse_anonymous_callers(anon_api, case, co_a):
    url = url_for(case, co_a)
    resp = _send(anon_api, case, url)
    assert resp.status_code == 401, f"{case.method} {url} -> {resp.status_code}"
    assert resp.json()["code"] == "NOT_AUTHENTICATED"


@pytest.mark.parametrize("case", ADMIN_GLOBAL, ids=ADMIN_GLOBAL_IDS)
def test_technical_admin_only_global_routes_refuse_company_admins(
    api, hr_admin, outsider, case, co_a
):
    url = url_for(case, co_a)
    for user in (hr_admin, outsider):
        resp = _send(api(user), case, url, _body(case))
        assert resp.status_code == 403, f"{case.method} {url} as {user.email}: {resp.status_code}"
        assert resp.json()["code"] == "FORBIDDEN"


@pytest.mark.parametrize("case", OPEN_GLOBAL_GET, ids=OPEN_GLOBAL_GET_IDS)
def test_signed_in_routes_are_open_to_any_user_with_no_company(api, make_user, case, co_a):
    loner = make_user()
    resp = api(loner).get(url_for(case, co_a))
    assert resp.status_code == 200, f"GET {case.route.pattern} -> {resp.status_code}"
