"""Resource limits and mass assignment on the new v1.6 inputs (U58; SEC-V16-05, SEC-V16-06).

* List caps: an answer list takes at most 100 items, a bulk skill create at most 100 names, a
  letter withdraw reason at most 500 characters. Over the cap is a 400, nothing is written.
* Explicit fields only: company, status, deactivation and ids sent by a client are ignored.
"""

from __future__ import annotations

import uuid

import pytest

from apps.jobs.models import RehireDefaults
from apps.masters.models import Signatory
from apps.offers.models import OfferLetter
from tests.integration.v16.helpers import offer_ready, ok
from tests.integration.w2.helpers import base
from tests.integration.w4.helpers import build_world, preview, release, withdraw

pytestmark = pytest.mark.django_db


def test_an_answer_list_takes_at_most_100_items(company, hr_admin, api):
    lst = ok(
        api(hr_admin).post(
            f"{base(company)}/masters/answer-lists", {"name": "Long"}, format="json"
        ),
        201,
    )
    resp = api(hr_admin).put(
        f"{base(company)}/masters/answer-lists/{lst['id']}/items",
        {"items": [{"label": f"Item {n}"} for n in range(101)]},
        format="json",
    )
    assert resp.status_code == 400, resp.content[:300]
    assert resp.json()["code"] in ("TOO_MANY_ITEMS", "VALIDATION_ERROR")
    listed = ok(api(hr_admin).get(f"{base(company)}/masters/answer-lists/{lst['id']}/items"))
    assert listed["items"] == []


def test_a_bulk_skill_create_takes_at_most_100_names(company, hr_admin, api):
    resp = api(hr_admin).post(
        f"{base(company)}/masters/skills/bulk-create",
        {"names": [f"Skill {n}" for n in range(101)]},
        format="json",
    )
    assert resp.status_code == 400, resp.content[:300]
    assert resp.json()["code"] in ("TOO_MANY_ROWS", "VALIDATION_ERROR")


def test_a_skill_name_over_60_characters_is_refused(company, hr_admin, api):
    resp = api(hr_admin).post(f"{base(company)}/masters/skills", {"name": "x" * 61}, format="json")
    assert resp.status_code == 400


def test_a_withdraw_reason_over_500_characters_is_refused(company, hr_admin, api):
    w = build_world(company)
    offer_ready(api, w)
    pv = ok(preview(api, w), 201)
    ok(release(api, w, pv["previewId"]), 201)
    letter = OfferLetter.objects.get(application=w.a, state="released")
    resp = withdraw(api, w, str(letter.pk), reason="r" * 501)
    assert resp.status_code == 400, resp.content[:300]
    letter.refresh_from_db()
    assert letter.state == "released", "a refused withdraw changes nothing"


def test_signatory_ignores_company_status_and_id_sent_by_the_client(
    company, other_company, hr_admin, api
):
    foreign_id = str(other_company.pk)
    given = str(uuid.uuid4())
    resp = api(hr_admin).post(
        f"{base(company)}/masters/signatories",
        {
            "name": "Plain Signer",
            "title": "HR",
            "company": foreign_id,
            "companyId": foreign_id,
            "status": "inactive",
            "id": given,
            "deactivatedAt": "2026-01-01T00:00:00Z",
        },
        format="json",
    )
    assert resp.status_code == 201, resp.content[:300]
    row = Signatory.objects.get(name="Plain Signer")
    assert row.company_id == company.pk
    assert row.status == "active"
    assert row.deactivated_at is None
    assert str(row.pk) != given


def test_rehire_defaults_ignore_company_and_audit_fields(company, other_company, hr_admin, api):
    resp = api(hr_admin).put(
        f"{base(company)}/settings/rehire-defaults",
        {
            "stageTemplateId": None,
            "formTemplateId": None,
            "visibility": "link_only",
            "company": str(other_company.pk),
            "createdBy": None,
        },
        format="json",
    )
    assert resp.status_code == 200, resp.content[:300]
    row = RehireDefaults.objects.get(company=company)
    assert row.company_id == company.pk
    assert RehireDefaults.objects.filter(company=other_company).count() == 0
