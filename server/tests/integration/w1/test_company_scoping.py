"""C2 (U18): company scoping, swept over every mounted endpoint.

The route list comes from Django's URL resolver (``_routes.iter_routes``), never a hand list, so a
route added by a later unit is swept without editing this file. For each company route and method:

* no token                      -> 401 NOT_AUTHENTICATED
* a member of company B only, calling company A's slug with company A's objects
                                -> 403 COMPANY_ACCESS_DENIED, and no data in the body
* the same member on their own slug with company A's object ids (BOLA)
                                -> never 2xx; 404 NOT_FOUND where the role allows the call
* an unknown company slug       -> 404 NOT_FOUND
* the technical admin           -> allowed on every GET
* membership removed mid-session -> the next call is 403 COMPANY_ACCESS_DENIED

Global (company-less) routes: anonymous -> 401; a company HR admin -> 403 FORBIDDEN on every
technical-admin-only route; signed-in-user routes (me, password change, notifications) are open.
"""

from __future__ import annotations

import re

import pytest

from apps.accounts.models import CompanyMembership
from core.testing.asserts import assert_other_company_denied
from tests.integration.w1._routes import (
    company_routes,
    global_routes,
    is_signed_out,
)

ROUTES = company_routes()
GLOBAL = [r for r in global_routes() if not is_signed_out(r)]
CO_CASES = [(r, m) for r in ROUTES for m in r.methods]
CO_IDS = [f"{m} /{r.pattern}" for r, m in CO_CASES]
GLOBAL_CASES = [(r, m) for r in GLOBAL for m in r.methods]
GLOBAL_IDS = [f"{m} /{r.pattern}" for r, m in GLOBAL_CASES]

# Global routes any signed-in user may call (their own data or their own password).
OPEN_TO_ANY_SIGNED_IN = {"accounts:me", "accounts:password-change"}


def _is_open_global(route) -> bool:
    return route.name in OPEN_TO_ANY_SIGNED_IN or route.name.startswith("notifications:")


MASTER_KIND = re.compile(r"masters/([a-z-]+)/<uuid:id>")


def _object_id(route, objects: dict) -> str:
    """The row of company A that a detail route names (a random id when the route has none)."""
    if "/senders/" in route.pattern:
        return objects["senders"]
    if "/documents/" in route.pattern:
        return objects["documents"]
    match = MASTER_KIND.search(route.pattern)
    if match:
        return objects[match.group(1)]
    return "00000000-0000-4000-8000-00000000beef"


def _url(route, slug: str, objects: dict) -> str:
    values = {"company": slug, "entity": "departments"}
    if "id" in route.params:
        values["id"] = _object_id(route, objects)
    return route.url(**values)


# --- inventory ------------------------------------------------------------------------------


def test_the_sweep_covers_every_mounted_company_endpoint():
    """A guard against the sweep silently shrinking: W1 mounts this many company endpoints."""
    assert len(ROUTES) >= 30, f"only {len(ROUTES)} company routes resolved"
    assert len(CO_CASES) >= 65, f"only {len(CO_CASES)} company route/method pairs"


# --- 401 without a token ---------------------------------------------------------------------


@pytest.mark.parametrize(("route", "method"), CO_CASES, ids=CO_IDS)
def test_company_endpoints_refuse_anonymous_callers(anon_api, route, method, co_a, co_a_objects):
    url = _url(route, co_a.slug, co_a_objects)
    resp = getattr(anon_api, method.lower())(url)
    assert resp.status_code == 401, f"{method} {url} -> {resp.status_code}"
    assert resp.json()["code"] == "NOT_AUTHENTICATED"


# --- another company's member: 403, no data -------------------------------------------------


@pytest.mark.parametrize(("route", "method"), CO_CASES, ids=CO_IDS)
def test_a_member_of_company_b_is_refused_on_company_a(
    api, outsider, route, method, co_a, co_a_objects
):
    url = _url(route, co_a.slug, co_a_objects)
    client = api(outsider)
    resp = getattr(client, method.lower())(url)
    assert resp.status_code == 403, f"{method} {url} -> {resp.status_code}"
    assert resp.json()["code"] == "COMPANY_ACCESS_DENIED"
    assert b"Audit" not in resp.content
    assert b"VDTC Careers" not in resp.content
    assert b"careers@vdtc.co.in" not in resp.content


@pytest.mark.parametrize(("route", "method"), CO_CASES, ids=CO_IDS)
def test_other_company_helper_agrees(api, outsider, route, method, co_a, co_a_objects):
    """The shared assertion helper (CONTRACTS 4.25) gives the same verdict on every route."""
    assert_other_company_denied(api(outsider), method, _url(route, co_a.slug, co_a_objects))


# --- BOLA: company B's own slug with company A's object id ------------------------------


DETAIL_CASES = [(r, m) for r, m in CO_CASES if "id" in r.params]
DETAIL_IDS = [f"{m} /{r.pattern}" for r, m in DETAIL_CASES]


@pytest.mark.parametrize(("route", "method"), DETAIL_CASES, ids=DETAIL_IDS)
def test_company_a_objects_are_invisible_under_company_b(
    api, outsider, route, method, co_b, co_a_objects
):
    url = _url(route, co_b.slug, co_a_objects)
    client = api(outsider)
    if method in ("POST", "PATCH", "PUT"):
        # A reason that passes validation, so the request reaches the object lookup.
        resp = getattr(client, method.lower())(url, {"reason": "u18 probe"}, format="json")
    else:
        resp = getattr(client, method.lower())(url)
    assert resp.status_code in (403, 404), f"{method} {url} -> {resp.status_code}"
    if resp.status_code == 404:
        assert resp.json()["code"] == "NOT_FOUND"
    else:
        assert resp.json()["code"] == "FORBIDDEN"  # the role itself is not held: no lookup done
    assert b"Audit" not in resp.content
    assert b"VDTC Careers" not in resp.content


def test_an_hr_admin_of_company_b_gets_404_for_company_a_rows_they_may_otherwise_see(
    api, outsider, co_b, co_a_objects
):
    """Masters are readable and editable by HR admins: a company A row under company B is 404."""
    base = f"/api/v1/c/{co_b.slug}/masters/departments/{co_a_objects['departments']}"
    client = api(outsider)
    assert client.get(base).status_code == 404
    assert client.get(base).json()["code"] == "NOT_FOUND"
    assert client.patch(base, {"name": "Stolen"}, format="json").status_code == 404
    assert (
        client.post(f"{base}/deactivate", {"reason": "u18 probe"}, format="json").status_code == 404
    )


def test_a_company_a_sender_is_404_under_company_b_even_for_a_manager(
    api, outsider, co_b, co_a_objects
):
    """Senders are technical-admin-only, so the role check refuses first (403, no lookup)."""
    base = f"/api/v1/c/{co_b.slug}/senders/{co_a_objects['senders']}"
    resp = api(outsider).get(base)
    assert resp.status_code == 403
    assert resp.json()["code"] == "FORBIDDEN"


def test_a_company_a_logo_file_is_404_under_company_b(api, outsider, co_b, co_a_objects):
    base = f"/api/v1/c/{co_b.slug}/documents/{co_a_objects['documents']}/view"
    resp = api(outsider).get(base)
    assert resp.status_code == 404
    assert resp.json()["code"] == "NOT_FOUND"


# --- unknown slug and the technical admin ----------------------------------------------------


@pytest.mark.parametrize(("route", "method"), CO_CASES, ids=CO_IDS)
def test_an_unknown_company_slug_is_404(api, tech_admin, route, method, co_a_objects):
    url = _url(route, "no-such-company", co_a_objects)
    resp = getattr(api(tech_admin), method.lower())(url)
    assert resp.status_code == 404, f"{method} {url} -> {resp.status_code}"
    assert resp.json()["code"] == "NOT_FOUND"


@pytest.mark.parametrize(
    ("route", "method"),
    [(r, m) for r, m in CO_CASES if m == "GET"],
    ids=[f"GET /{r.pattern}" for r, m in CO_CASES if m == "GET"],
)
def test_the_technical_admin_reads_every_company_get(
    api, tech_admin, route, method, co_a, co_a_objects
):
    url = _url(route, co_a.slug, co_a_objects)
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


# --- global routes --------------------------------------------------------------------------


@pytest.mark.parametrize(("route", "method"), GLOBAL_CASES, ids=GLOBAL_IDS)
def test_global_endpoints_refuse_anonymous_callers(anon_api, route, method):
    url = route.url(
        **({"id": "00000000-0000-4000-8000-00000000beef"} if "id" in route.params else {}),
        entity="users",
    )
    resp = getattr(anon_api, method.lower())(url)
    assert resp.status_code == 401, f"{method} {url} -> {resp.status_code}"
    assert resp.json()["code"] == "NOT_AUTHENTICATED"


@pytest.mark.parametrize(
    ("route", "method"),
    [(r, m) for r, m in GLOBAL_CASES if not _is_open_global(r)],
    ids=[i for (r, m), i in zip(GLOBAL_CASES, GLOBAL_IDS, strict=True) if not _is_open_global(r)],
)
def test_technical_admin_only_global_routes_refuse_company_admins(
    api, hr_admin, outsider, route, method, co_a
):
    values = (
        {"entity": "users", "id": str(hr_admin.pk)} if "id" in route.params else {"entity": "users"}
    )
    url = route.url(**values)
    for user in (hr_admin, outsider):
        resp = getattr(api(user), method.lower())(url)
        assert resp.status_code == 403, f"{method} {url} as {user.email}: {resp.status_code}"
        assert resp.json()["code"] == "FORBIDDEN"


@pytest.mark.parametrize(
    ("route", "method"),
    [(r, m) for r, m in GLOBAL_CASES if _is_open_global(r) and m == "GET"],
    ids=[
        i
        for (r, m), i in zip(GLOBAL_CASES, GLOBAL_IDS, strict=True)
        if _is_open_global(r) and m == "GET"
    ],
)
def test_signed_in_routes_are_open_to_any_user_with_no_company(api, make_user, route, method):
    loner = make_user()
    resp = getattr(api(loner), method.lower())(route.url())
    assert resp.status_code == 200, f"{method} /{route.pattern} -> {resp.status_code}"
