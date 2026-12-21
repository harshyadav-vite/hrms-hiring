"""Isolation sweep over every v1.6 endpoint, two companies (U58; SEC-V16-02 and SEC-V16-08).

Two kinds of cases:

* an outsider (a user of the other company) calling the company's URL is refused: 403
  ``COMPANY_ACCESS_DENIED`` or 404, never 2xx, and nothing changes;
* a user of the company calling the company's URL with another company's ids gets 400 or 404,
  never 2xx, and the other company's rows do not change.
"""

from __future__ import annotations

import pytest

from apps.applications.factories import ApplicationFactory
from apps.applications.models import ApplicationTag, Tag
from apps.jobs.factories import JobPostFactory
from apps.masters.models import ReasonOption
from apps.stages.factories import StageTemplateFactory
from core.testing.asserts import assert_other_company_denied
from core.testing.clients import client_for
from tests.integration.v16.helpers import ok
from tests.integration.w2.helpers import base

pytestmark = pytest.mark.django_db

ADMIN_COMPANIES = "/api/v1/admin/companies"  # the technical admin area (companies.create)


@pytest.fixture
def foreign(other_company, outsider, api):
    """Ids and rows that belong to the other company only."""
    job = JobPostFactory(company=other_company, state="published", visibility="public")
    app = ApplicationFactory(job_post=job, company=other_company, stage="applied")
    tag = Tag.objects.create(company=other_company, name="Foreign tag")
    tag2 = Tag.objects.create(company=other_company, name="Foreign target")
    ApplicationTag.objects.create(application=app, tag=tag)
    reason = ReasonOption.objects.create(
        company=other_company, category="candidate_withdraw", label="Foreign reason"
    )
    stage = StageTemplateFactory(company=other_company, name="Foreign stages")
    lst = ok(
        api(outsider).post(
            f"{base(other_company)}/masters/answer-lists", {"name": "Foreign list"}, format="json"
        ),
        201,
    )
    sig = ok(
        api(outsider).post(
            f"{base(other_company)}/masters/signatories",
            {"name": "Foreign signer", "title": "Foreign"},
            format="json",
        ),
        201,
    )
    return {
        "job": job,
        "app": app,
        "tag": tag,
        "tag2": tag2,
        "reason": reason,
        "stage": stage,
        "list": str(lst["id"]),
        "signatory": str(sig["id"]),
    }


def _urls(company, ids: dict) -> list[tuple[str, str, dict | None]]:
    """(method, url, body) for every new v1.6 endpoint, in the company's own URL space."""
    b = base(company)
    return [
        (
            "put",
            f"{b}/settings/rehire-defaults",
            {"stageTemplateId": ids["stage"], "formTemplateId": None, "visibility": "link_only"},
        ),
        ("get", f"{b}/applications/stage-counts/{ids['job']}", None),
        ("get", f"{b}/jobs/{ids['job']}", None),
        ("get", f"{b}/applications?job={ids['job']}&open=true", None),
        ("patch", f"{b}/tags/{ids['tag']}", {"name": "Hijacked"}),
        ("post", f"{b}/tags/{ids['tag']}/merge", {"targetId": ids["tag2"]}),
        ("post", f"{b}/tags/{ids['tag']}/deactivate", {"reason": "Hijack attempt"}),
        ("post", f"{b}/tags/{ids['tag']}/activate", {}),
        ("post", f"{b}/applications/{ids['app']}/tags", {"name": "Hijacked"}),
        ("get", f"{b}/masters/answer-lists/{ids['list']}/items", None),
        (
            "put",
            f"{b}/masters/answer-lists/{ids['list']}/items",
            {"items": [{"label": "Hijacked"}]},
        ),
        ("patch", f"{b}/masters/reasons/{ids['reason']}", {"label": "Hijacked"}),
        ("post", f"{b}/masters/reasons/{ids['reason']}/deactivate", {"reason": "Hijack attempt"}),
        (
            "patch",
            f"{b}/masters/signatories/{ids['signatory']}",
            {"name": "Hijacked", "title": "X"},
        ),
    ]


def _ids_for(company, foreign: dict) -> dict:
    return {
        "job": str(foreign["job"].pk),
        "app": str(foreign["app"].pk),
        "tag": str(foreign["tag"].pk),
        "tag2": str(foreign["tag2"].pk),
        "stage": str(foreign["stage"].pk),
        "reason": str(foreign["reason"].pk),
        "list": foreign["list"],
        "signatory": foreign["signatory"],
    }


def test_outsider_is_refused_on_every_new_endpoint(company, other_company, outsider, foreign, api):
    own = {
        "job": "00000000-0000-0000-0000-000000000000",
        "app": "00000000-0000-0000-0000-000000000000",
        "tag": "00000000-0000-0000-0000-000000000000",
        "tag2": "00000000-0000-0000-0000-000000000000",
        "reason": "00000000-0000-0000-0000-000000000000",
        "list": "00000000-0000-0000-0000-000000000000",
        "signatory": "00000000-0000-0000-0000-000000000000",
        "stage": "00000000-0000-0000-0000-000000000000",
    }
    for method, url, body in _urls(company, own):
        assert_other_company_denied(client_for(outsider), method, url, body)
    assert Tag.objects.get(pk=foreign["tag"].pk).name == "Foreign tag"


def test_company_users_cannot_reach_another_companys_rows_by_id(company, hr_admin, foreign, api):
    ids = _ids_for(company, foreign)
    client = api(hr_admin)
    # company-wide lists carry no foreign id: they answer 200 and never show the other company
    for url in (f"{base(company)}/tags/admin", f"{base(company)}/masters/skills/unlisted"):
        listed = client.get(url)
        assert listed.status_code == 200, f"GET {url} -> {listed.status_code}"
        assert "Foreign" not in listed.content.decode(), f"GET {url} leaks another company"
    failures = []
    for method, url, body in _urls(company, ids):
        call = getattr(client, method)
        resp = call(url, body, format="json") if body is not None else call(url)
        if "?" in url and method == "get":
            # a list filtered by another company's id: no row of that company may come back
            assert resp.status_code in (200, 400, 404), f"{url} -> {resp.status_code}"
            rows = resp.json()
            rows = rows["results"] if isinstance(rows, dict) else rows
            assert not [r for r in rows if r.get("id") == str(foreign["app"].pk)]
            continue
        if url.endswith("/applications/bulk/tag"):
            # QUESTION-U58-02: the bulk tag call answers 200 for a selection it cannot resolve in
            # this company; accepted only when the other company's application is untouched
            if (
                resp.status_code != 200
                or ApplicationTag.objects.filter(application=foreign["app"]).count() != 1
            ):
                failures.append(f"{method.upper()} {url} -> {resp.status_code}")
            continue
        if resp.status_code not in (400, 404):
            failures.append(f"{method.upper()} {url} -> {resp.status_code}")
    assert not failures, failures
    assert Tag.objects.get(pk=foreign["tag"].pk).name == "Foreign tag"
    assert Tag.objects.get(pk=foreign["tag"].pk).status == "active"
    assert ReasonOption.objects.get(pk=foreign["reason"].pk).label == "Foreign reason"
    assert ApplicationTag.objects.filter(application=foreign["app"]).count() == 1


def test_the_admin_company_list_is_technical_admin_only(tech_admin, hr_admin, api):
    url = ADMIN_COMPANIES
    assert client_for(hr_admin).get(url).status_code == 403
    assert client_for(tech_admin).get(url).status_code == 200


def test_bulk_tag_reports_another_companys_id_as_not_found(company, hr_admin, foreign, api):
    """Bulk results (core/bulk.py): another company's id is a failed row with NOT_FOUND, exactly
    like a missing id, and the row is untouched (answer to QUESTION-U58-02)."""
    url = f"{base(company)}/applications/bulk/tag"
    resp = api(hr_admin).post(
        url, {"ids": [str(foreign["app"].pk)], "name": "Hijacked"}, format="json"
    )
    assert resp.status_code == 200, resp.content[:300]
    body = resp.json()
    rows = [r for r in body["results"] if r["id"] == str(foreign["app"].pk)]
    assert rows, "the foreign id must appear in results"
    assert rows[0]["ok"] is False
    assert rows[0]["code"] == "NOT_FOUND"
    assert body["failed"] == 1
    assert (
        ApplicationTag.objects.filter(application=foreign["app"]).count() == 1
    )  # the fixture's own
    assert not Tag.objects.filter(company=other_company_of(foreign), name="Hijacked").exists()


def other_company_of(foreign: dict):
    return foreign["app"].company
