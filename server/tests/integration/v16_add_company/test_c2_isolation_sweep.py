"""C2 (U43): isolation sweep on a third company created through the API (SEC-V16-08).

Every company route the route specs know (the v1.6 masters, skills, qualifications, answer lists and
their items, reason lists, signatories, the company settings and the W1-W5 apps) is called with the
ids of one company, under that company's slug and by a member of another company, for every ordered
pair of the three companies: VDTC (seeded), Demo Co (copied through the API) and Third Co (created
through the API with no masters). The answer must be 403 (or 404 for a row id), never a 2xx, and no
body may name the company that owns the rows.

The sweep is one test with one set-up: a per-case fixture would re-seed VDTC and re-create two
companies through the API for every one of the ~2000 calls. Failures are collected per
(route, owner, caller) and reported together.

Routes that the route specs mark ``global_object`` (one row visible from every company by design,
such as K01 blacklist entries) are excluded: the W1 sweep tests them with their key rules. A route
added later is swept automatically through its RouteSpec.
"""

from __future__ import annotations

import pytest
from django.db import transaction

from tests.integration.route_spec import kwargs_for, sweep_cases, url_for

pytestmark = pytest.mark.django_db

SWEPT = [
    c
    for c in sweep_cases()
    if c.route.is_company
    and c.spec.access not in ("signed_out", "public")
    and c.spec.global_object is None
]
V16_ROUTES = {
    "masters:skills",
    "masters:qualifications",
    "masters:answer-lists",
    "masters:answer-lists-items",
    "masters:reasons",
    "masters:signatories",
    "masters:locations",
    "masters:skills-unlisted",
    "masters:skills-bulk-create",
}
ORDERED_PAIRS = [
    (owner, caller)
    for owner in ("vdtc", "demo", "third")
    for caller in ("vdtc", "demo", "third")
    if owner != caller
]


def _body(case):
    if case.method in ("POST", "PUT", "PATCH"):
        return case.spec.body or {}
    return None


def test_the_sweep_covers_the_v16_company_routes_and_the_third_company():
    names = {c.route.name for c in SWEPT}
    assert V16_ROUTES <= names, sorted(V16_ROUTES - names)
    assert len(SWEPT) >= 65, f"only {len(SWEPT)} swept company route/method pairs"


def test_no_member_of_one_company_reaches_another_companys_data(
    api, vdtc, demo, third, hr_admin, demo_hr, third_hr
):
    companies = {"vdtc": vdtc, "demo": demo, "third": third}
    members = {"vdtc": hr_admin, "demo": demo_hr, "third": third_hr}
    client_for = {key: api(user) for key, user in members.items()}
    failures: list[str] = []
    checked = 0
    for case in SWEPT:
        for owner_key, caller_key in ORDERED_PAIRS:
            owner = companies[owner_key]
            # url_kwargs creates rows (some with fixed unique values): each check runs in a savepoint
            # that is rolled back, so the next call starts from the same state.
            with transaction.atomic():
                url = url_for(case, owner, kwargs=kwargs_for(case.spec, owner))
                send = getattr(client_for[caller_key], case.method.lower())
                if case.method in ("POST", "PUT", "PATCH"):
                    resp = send(url, _body(case), format="json")
                else:
                    resp = send(url)
                transaction.set_rollback(True)
            checked += 1
            where = f"{case.method} {url} owner={owner_key} caller={caller_key}"
            if resp.status_code not in (403, 404):
                failures.append(f"{where}: {resp.status_code}")
            elif owner.name.encode() in resp.content:
                failures.append(f"{where}: company name leaked")
    assert checked == len(SWEPT) * len(ORDERED_PAIRS)
    assert failures == [], "\n".join(failures[:50])
