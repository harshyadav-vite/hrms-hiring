"""Requisitions API (U11 C2): permission matrix with allowed, denied and other-company cases for
every endpoint, row scoping, filters, bulk, export, history and notifications."""

from __future__ import annotations

import datetime as dt
import io
import uuid

import pytest
from openpyxl import load_workbook

from apps.masters.models import Department
from apps.notifications.models import Notification
from apps.requisitions.factories import RequisitionFactory
from apps.requisitions.models import Requisition
from core.models import Event
from core.testing.asserts import (
    assert_event,
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def tax(company):
    return Department.objects.create(company=company, name="Tax", code="TAX")


@pytest.fixture
def hm(make_user, company, department):
    return make_user(company=company, roles=["hiring_manager"], departments=[department])


@pytest.fixture
def other_hm(make_user, company, tax):
    return make_user(company=company, roles=["hiring_manager"], departments=[tax])


@pytest.fixture
def base(company):
    return f"/api/v1/c/{company.slug}/requisitions"


def body(department, **over):
    payload = {
        "department": str(department.pk),
        "roleTitle": "Audit Associate",
        "grade": "L2",
        "openings": 2,
        "reason": "new_role",
        "justification": "New engagement",
        "budgetMin": 400000,
        "budgetMax": 600000,
        "targetJoining": "2027-02-01",
    }
    payload.update(over)
    return payload


def make_req(company, department, raised_by, **over):
    over.setdefault("state", "submitted")
    if over["state"] == "draft":
        over.setdefault("number", None)
    over.setdefault("decided_by", None)
    over.setdefault("decided_at", None)
    return RequisitionFactory(company=company, department=department, raised_by=raised_by, **over)


# --- create and read ---


def test_create_returns_the_camel_case_draft(api, hm, company, department, base):
    resp = api(hm).post(base, body(department), format="json")
    assert resp.status_code == 201, resp.content
    data = resp.json()
    assert data["state"] == "draft" and data["number"] is None
    assert data["roleTitle"] == "Audit Associate" and data["departmentName"] == "Audit"
    assert data["budgetMin"] == 400000 and data["targetJoining"] == "2027-02-01"
    assert data["raisedByName"] and data["updatedAt"]
    assert data["actions"] == {
        "edit": True, "submit": True, "approve": False, "return": False, "close": False,
    }  # fmt: skip
    assert_event("requisitions.requisition.created", subject=Requisition.objects.get())


def test_create_field_errors_are_camel_case(api, hm, department, base):
    resp = api(hm).post(base, body(department, openings=0, roleTitle=""), format="json")
    problem = assert_problem(resp, 400, "VALIDATION_ERROR")
    assert set(problem["fieldErrors"]) == {"openings", "roleTitle"}


def test_replacement_without_replacing_whom_is_a_validation_error(api, hm, department, base):
    resp = api(hm).post(base, body(department, reason="replacement"), format="json")
    problem = assert_problem(resp, 400, "VALIDATION_ERROR")
    assert "replacingWhom" in problem["fieldErrors"]


def test_create_needs_a_key_only_hr_admin_and_hm_have(
    api, hr_admin, hm, recruiter, panel_user, outsider, company, department, base
):
    assert_permission_matrix(
        base, "post", allowed=[hr_admin, hm], denied=[recruiter, panel_user, outsider],
        data_factory=lambda user: body(department),
    )  # fmt: skip


def test_list_permission_matrix(api, hr_admin, recruiter, hm, panel_user, outsider, base):
    assert_permission_matrix(
        base, "get", allowed=[hr_admin, recruiter, hm], denied=[panel_user, outsider]
    )


def test_other_company_list_and_detail(api, outsider, company, department, hm, base):
    req = make_req(company, department, hm)
    assert_other_company_denied(api(outsider), "get", base)
    assert_other_company_denied(api(outsider), "get", f"{base}/{req.pk}")


def test_detail_other_company_requisition_is_404_even_for_an_hr_admin_of_that_company(
    api, hr_admin, other_company, make_user
):
    foreign_dept = Department.objects.create(company=other_company, name="Tax", code="TAX")
    foreign = make_req(other_company, foreign_dept, make_user(company=other_company))
    resp = api(hr_admin).get(f"/api/v1/c/vdtc/requisitions/{foreign.pk}")
    assert_problem(resp, 404, "NOT_FOUND")


# --- scoping ---


def test_hr_admin_and_recruiter_see_every_requisition_of_the_company(
    api, hr_admin, recruiter, company, department, tax, hm, other_hm, base
):
    make_req(company, department, hm)
    make_req(company, tax, other_hm)
    for user in (hr_admin, recruiter):
        assert api(user).get(base).json()["count"] == 2


def test_hiring_manager_sees_own_departments_and_own_raised(
    api, hm, other_hm, make_user, company, department, tax, base
):
    in_dept = make_req(company, department, make_user(company=company))
    mine_elsewhere = make_req(company, tax, hm)
    make_req(company, tax, other_hm)
    resp = api(hm).get(base).json()
    assert {r["id"] for r in resp["results"]} == {str(in_dept.pk), str(mine_elsewhere.pk)}


def test_hiring_manager_cannot_open_a_requisition_outside_scope(
    api, hm, other_hm, company, tax, base
):
    hidden = make_req(company, tax, other_hm)
    for suffix in ("", "/history"):
        assert_problem(api(hm).get(f"{base}/{hidden.pk}{suffix}"), 404, "NOT_FOUND")
    resp = api(hm).post(f"{base}/{hidden.pk}/submit", {}, format="json")
    assert_problem(resp, 404, "NOT_FOUND")


def test_bad_id_is_404_not_500(api, hr_admin, base):
    assert api(hr_admin).get(f"{base}/{uuid.uuid4()}").status_code == 404


# --- list: filters, search, sort ---


@pytest.fixture
def mix(company, department, tax, hm, other_hm):
    a = make_req(company, department, hm, number="REQ-VDTC-2026-0001", role_title="Audit Associate",
                 state="submitted", target_joining=dt.date(2027, 1, 10), reason="new_role")  # fmt: skip
    b = make_req(company, tax, other_hm, number="REQ-VDTC-2026-0002", role_title="Tax Manager",
                 state="approved", target_joining=dt.date(2027, 3, 1), reason="replacement",
                 replacing_whom="R. Gupta", decided_by=hm, decided_at=dt.datetime.now(dt.UTC))  # fmt: skip
    c = make_req(company, department, hm, state="draft", role_title="Intern", reason="new_role",
                 target_joining=dt.date(2027, 6, 1))  # fmt: skip
    return a, b, c


def ids(resp):
    return [r["id"] for r in resp.json()["results"]]


def test_filters(api, hr_admin, mix, department, tax, hm, base):
    a, b, c = mix
    client = api(hr_admin)
    assert set(ids(client.get(f"{base}?state=approved,draft"))) == {str(b.pk), str(c.pk)}
    assert ids(client.get(f"{base}?reason=replacement")) == [str(b.pk)]
    assert set(ids(client.get(f"{base}?department={tax.pk}"))) == {str(b.pk)}
    assert set(ids(client.get(f"{base}?raisedBy={hm.pk}"))) == {str(a.pk), str(c.pk)}
    got = ids(client.get(f"{base}?targetJoining_from=2027-02-01&targetJoining_to=2027-03-31"))
    assert got == [str(b.pk)]
    today = dt.date.today().isoformat()
    assert len(ids(client.get(f"{base}?createdAt_from={today}&createdAt_to={today}"))) == 3
    assert ids(client.get(f"{base}?createdAt_to=2000-01-01")) == []


def test_bad_filter_values_are_400(api, hr_admin, base):
    assert_problem(api(hr_admin).get(f"{base}?state=bogus"), 400, "VALIDATION_ERROR")
    assert_problem(api(hr_admin).get(f"{base}?raisedBy=nope"), 400, "VALIDATION_ERROR")
    assert_problem(
        api(hr_admin).get(f"{base}?targetJoining_from=31-01-2027"), 400, "VALIDATION_ERROR"
    )


def test_search_by_number_and_role_title(api, hr_admin, mix, base):
    a, b, _ = mix
    assert ids(api(hr_admin).get(f"{base}?search=0002")) == [str(b.pk)]
    assert ids(api(hr_admin).get(f"{base}?search=associate")) == [str(a.pk)]
    assert ids(api(hr_admin).get(f"{base}?search=zzz")) == []


def test_sort_and_pagination(api, hr_admin, mix, base):
    titles = [r["roleTitle"] for r in api(hr_admin).get(f"{base}?sort=roleTitle").json()["results"]]
    assert titles == ["Audit Associate", "Intern", "Tax Manager"]
    desc = [
        r["roleTitle"] for r in api(hr_admin).get(f"{base}?sort=-targetJoining").json()["results"]
    ]
    assert desc == ["Intern", "Tax Manager", "Audit Associate"]
    first = api(hr_admin).get(f"{base}?sort=roleTitle&pageSize=25").json()
    assert first["count"] == 3 and first["nextCursor"] is None
    assert_problem(api(hr_admin).get(f"{base}?sort=bogus"), 400, "VALIDATION_ERROR")


# --- edit ---


def test_patch_edits_and_checks_staleness(api, hm, company, department, base):
    req = make_req(company, department, hm, state="draft")
    client = api(hm)
    resp = client.patch(f"{base}/{req.pk}", {"openings": 7}, format="json")
    assert resp.status_code == 200 and resp.json()["openings"] == 7
    stale = client.patch(
        f"{base}/{req.pk}",
        {"openings": 8, "expectedUpdatedAt": "2020-01-01T00:00:00Z"},
        format="json",
    )
    assert_problem(stale, 409, "STALE_WRITE")
    fresh = client.patch(
        f"{base}/{req.pk}",
        {"openings": 9, "expectedUpdatedAt": resp.json()["updatedAt"]},
        format="json",
    )
    assert fresh.status_code == 200 and fresh.json()["openings"] == 9


def test_patch_of_an_approved_requisition_is_locked(api, hm, company, department, base):
    req = make_req(company, department, hm, state="approved")
    resp = api(hm).patch(f"{base}/{req.pk}", {"openings": 9}, format="json")
    assert_problem(resp, 409, "REQUISITION_LOCKED")


def test_patch_permission_matrix(
    api, hr_admin, hm, other_hm, recruiter, panel_user, outsider, company, department, base
):
    req = make_req(company, department, hm, state="draft")
    url = f"{base}/{req.pk}"
    assert_permission_matrix(url, "patch", allowed=[hm], denied=[recruiter, panel_user, outsider],
                             data_factory=lambda u: {"openings": 3})  # fmt: skip
    # others who hold the key but did not raise it are refused by the service, not shown it
    assert_problem(api(hr_admin).patch(url, {"openings": 3}, format="json"), 403, "FORBIDDEN")
    assert_problem(api(other_hm).patch(url, {"openings": 3}, format="json"), 404, "NOT_FOUND")
    assert_other_company_denied(api(outsider), "patch", url, {"openings": 3})


# --- submit ---


def test_submit_flow_and_permission_matrix(
    api, hr_admin, hm, other_hm, recruiter, panel_user, outsider, company, department, base
):
    req = make_req(company, department, hm, state="draft")
    url = f"{base}/{req.pk}/submit"
    assert_permission_matrix(url, "post", allowed=[hm], denied=[recruiter, panel_user, outsider],
                             data_factory=lambda u: {})  # fmt: skip
    assert_other_company_denied(api(outsider), "post", url, {})
    req.refresh_from_db()
    assert req.state == "submitted" and req.number.startswith("REQ-VDTC-")  # the allowed call
    again = api(hm).post(url, {}, format="json")
    assert_problem(again, 409, "STATE_NOT_ALLOWED")
    assert_event("requisitions.requisition.submitted", count=1)


def test_submit_needs_complete_data(api, hm, company, department, base):
    req = make_req(company, department, hm, state="draft", budget_min=None, budget_max=None)
    resp = api(hm).post(f"{base}/{req.pk}/submit", {}, format="json")
    problem = assert_problem(resp, 400, "VALIDATION_ERROR")
    assert {"budgetMin", "budgetMax"} <= set(problem["fieldErrors"])


# --- approve / return / close ---


def test_approve_flow_and_permission_matrix(
    api, hr_admin, hm, recruiter, panel_user, outsider, company, department, base
):
    req = make_req(company, department, hm)
    url = f"{base}/{req.pk}/approve"
    assert_permission_matrix(url, "post", allowed=[hr_admin], denied=[hm, recruiter, panel_user, outsider],
                             data_factory=lambda u: {})  # fmt: skip
    req.refresh_from_db()
    assert req.state == "approved"  # the allowed call in the matrix really approved it
    assert_other_company_denied(api(outsider), "post", url, {})
    again = api(hr_admin).post(url, {}, format="json")
    assert_problem(again, 409, "STATE_NOT_ALLOWED")
    assert_event("requisitions.requisition.approved", count=1)


def test_return_needs_a_comment_and_permission_matrix(
    api, hr_admin, hm, recruiter, panel_user, outsider, company, department, base
):
    req = make_req(company, department, hm)
    url = f"{base}/{req.pk}/return"
    assert_permission_matrix(url, "post", allowed=[], denied=[hm, recruiter, panel_user, outsider],
                             data_factory=lambda u: {"comment": "x"})  # fmt: skip
    assert_other_company_denied(api(outsider), "post", url, {"comment": "x"})
    missing = api(hr_admin).post(url, {"comment": "  "}, format="json")
    assert "comment" in assert_problem(missing, 400, "VALIDATION_ERROR")["fieldErrors"]
    ok = api(hr_admin).post(url, {"comment": "Lower the budget"}, format="json")
    assert ok.status_code == 200
    assert ok.json()["state"] == "returned" and ok.json()["decisionNote"] == "Lower the budget"
    assert_problem(
        api(hr_admin).post(url, {"comment": "again"}, format="json"), 409, "STATE_NOT_ALLOWED"
    )


def test_close_permission_matrix(
    api, hr_admin, hm, recruiter, panel_user, outsider, company, department, base
):
    req = make_req(company, department, hm, state="approved")
    url = f"{base}/{req.pk}/close"
    assert_permission_matrix(url, "post", allowed=[], denied=[hm, recruiter, panel_user, outsider],
                             data_factory=lambda u: {})  # fmt: skip
    assert_other_company_denied(api(outsider), "post", url, {})
    resp = api(hr_admin).post(url, {"comment": "Filled"}, format="json")
    assert resp.status_code == 200 and resp.json()["state"] == "closed"
    assert_problem(api(hr_admin).post(url, {}, format="json"), 409, "STATE_NOT_ALLOWED")
    assert_event("requisitions.requisition.closed", count=1)


def test_self_approval_is_refused_over_the_api(api, make_user, company, department, base):
    admin = make_user(company=company, roles=["hr_admin"], departments=[department])
    own = make_req(company, department, admin)
    for action, data in (("approve", {}), ("return", {"comment": "no"})):
        resp = api(admin).post(f"{base}/{own.pk}/{action}", data, format="json")
        assert_problem(resp, 403, "SELF_APPROVAL_NOT_ALLOWED")
    own.refresh_from_db()
    assert own.state == "submitted"
    detail = api(admin).get(f"{base}/{own.pk}").json()
    assert detail["actions"]["approve"] is False and detail["actions"]["return"] is False


def test_technical_admin_override_over_the_api(api, tech_admin, company, department, base):
    own = make_req(company, department, tech_admin)
    resp = api(tech_admin).post(f"{base}/{own.pk}/approve", {}, format="json")
    assert resp.status_code == 200 and resp.json()["state"] == "approved"
    assert_event("requisitions.requisition.sod_overridden", subject=own)


def test_a_decision_replays_with_the_same_idempotency_key(
    api, hr_admin, hm, company, department, base
):
    req = make_req(company, department, hm)
    client = api(hr_admin)
    key = "approve-key-0001"
    first = client.post(f"{base}/{req.pk}/approve", {}, format="json", HTTP_IDEMPOTENCY_KEY=key)
    second = client.post(f"{base}/{req.pk}/approve", {}, format="json", HTTP_IDEMPOTENCY_KEY=key)
    assert first.status_code == second.status_code == 200
    assert second["Idempotent-Replay"] == "true"
    assert_event("requisitions.requisition.approved", count=1)


# --- history ---


def test_history_lists_events_with_before_after(api, hr_admin, hm, company, department, base):
    client = api(hm)
    created = client.post(base, body(department), format="json").json()
    client.post(f"{base}/{created['id']}/submit", {}, format="json")
    api(hr_admin).post(f"{base}/{created['id']}/return", {"comment": "Fix"}, format="json")
    results = api(hr_admin).get(f"{base}/{created['id']}/history").json()["results"]
    types = [r["eventType"] for r in results]
    assert types == [
        "requisitions.requisition.returned",
        "requisitions.requisition.submitted",
        "requisitions.requisition.created",
    ]
    returned = results[0]
    assert returned["changes"]["state"] == {"before": "submitted", "after": "returned"}
    assert "Fix" in returned["summary"]


def test_history_permission_matrix(
    api, hr_admin, recruiter, hm, panel_user, outsider, company, department, base
):
    req = make_req(company, department, hm)
    url = f"{base}/{req.pk}/history"
    assert_permission_matrix(
        url, "get", allowed=[hr_admin, recruiter, hm], denied=[panel_user, outsider]
    )
    assert_other_company_denied(api(outsider), "get", url)


# --- notifications ---


def test_submit_notifies_hr_admins_but_not_the_raiser_or_other_roles(
    api, hr_admin, make_user, hm, recruiter, tech_admin, company, department, base, mail_outbox
):
    second_admin = make_user(company=company, roles=["hr_admin"])
    raiser_admin = make_user(company=company, roles=["hr_admin"], departments=[department])
    req = make_req(company, department, raiser_admin, state="draft")
    resp = api(raiser_admin).post(f"{base}/{req.pk}/submit", {}, format="json")
    assert resp.status_code == 200
    rows = Notification.objects.filter(type="requisition.awaiting_approval")
    assert {n.user_id for n in rows} == {hr_admin.pk, second_admin.pk}
    note = rows.first()
    assert resp.json()["number"] in note.title
    assert note.link == f"/c/vdtc/requisitions/{req.pk}" and note.company_id == company.pk


def test_decision_notifies_the_raiser(api, hr_admin, hm, company, department, base):
    approved = make_req(company, department, hm)
    returned = make_req(company, department, hm)
    api(hr_admin).post(f"{base}/{approved.pk}/approve", {"note": "Fine"}, format="json")
    api(hr_admin).post(f"{base}/{returned.pk}/return", {"comment": "Fix it"}, format="json")
    rows = list(
        Notification.objects.filter(type="requisition.decided", user=hm).order_by("created_at")
    )
    assert len(rows) == 2
    assert {n.body for n in rows} == {"Fine", "Fix it"}
    assert any("approved" in n.title for n in rows) and any("returned" in n.title for n in rows)
    assert not Notification.objects.filter(user=hr_admin).exists()


def test_a_technical_admin_deciding_their_own_requisition_is_not_notified(
    api, tech_admin, company, department, base
):
    own = make_req(company, department, tech_admin)
    assert api(tech_admin).post(f"{base}/{own.pk}/approve", {}, format="json").status_code == 200
    assert not Notification.objects.filter(type="requisition.decided").exists()


# --- bulk ---


def test_bulk_approve_partial_failure(api, hr_admin, make_user, hm, company, department, base):
    admin = make_user(company=company, roles=["hr_admin"])
    ok = make_req(company, department, hm)
    already = make_req(company, department, hm, state="approved")
    own = make_req(company, department, admin)
    resp = api(admin).post(
        f"{base}/bulk/approve",
        {"ids": [str(ok.pk), str(already.pk), str(own.pk), str(uuid.uuid4()), "bad-id"]},
        format="json",
    )
    assert resp.status_code == 200, resp.content
    data = resp.json()
    assert (data["succeeded"], data["failed"]) == (1, 4)
    by_id = {r["id"]: r for r in data["results"]}
    assert by_id[str(ok.pk)]["ok"] is True
    assert by_id[str(already.pk)]["code"] == "STATE_NOT_ALLOWED"
    assert by_id[str(own.pk)]["code"] == "SELF_APPROVAL_NOT_ALLOWED"
    assert sorted(r["code"] for r in data["results"] if not r["ok"]).count("NOT_FOUND") == 1
    assert sorted(r["code"] for r in data["results"] if not r["ok"]).count("VALIDATION_ERROR") == 1
    ok.refresh_from_db(), own.refresh_from_db()
    assert ok.state == "approved" and own.state == "submitted"
    assert_event("requisitions.requisition.approved", subject=ok)
    assert_event("requisitions.requisition.bulk_approved")
    assert hr_admin  # fixture used for company membership only


def test_bulk_return_needs_a_comment_and_returns_each(api, hr_admin, hm, company, department, base):
    one, two = make_req(company, department, hm), make_req(company, department, hm)
    url = f"{base}/bulk/return"
    assert_problem(
        api(hr_admin).post(url, {"ids": [str(one.pk)]}, format="json"), 400, "VALIDATION_ERROR"
    )
    resp = api(hr_admin).post(
        url, {"ids": [str(one.pk), str(two.pk)], "comment": "Redo"}, format="json"
    )
    assert resp.json()["succeeded"] == 2
    one.refresh_from_db()
    assert one.state == "returned" and one.decision_note == "Redo"
    event = Event.objects.get(event_type="requisitions.requisition.bulk_returned")
    assert event.payload["comment"] == "Redo"


def test_bulk_by_filter(api, hr_admin, hm, company, department, base):
    make_req(company, department, hm)
    make_req(company, department, hm)
    make_req(company, department, hm, state="draft")
    resp = api(hr_admin).post(
        f"{base}/bulk/approve", {"filter": {"state": "submitted"}}, format="json"
    )
    assert resp.json()["succeeded"] == 2
    assert Requisition.objects.filter(state="approved").count() == 2


def test_bulk_never_reaches_another_company(
    api, hr_admin, outsider, other_company, make_user, company, department, base
):
    foreign_dept = Department.objects.create(company=other_company, name="Tax", code="TAX")
    foreign = make_req(other_company, foreign_dept, make_user(company=other_company))
    resp = api(hr_admin).post(f"{base}/bulk/approve", {"ids": [str(foreign.pk)]}, format="json")
    result = resp.json()["results"][0]
    assert result["ok"] is False and result["code"] == "NOT_FOUND"
    foreign.refresh_from_db()
    assert foreign.state == "submitted"


def test_bulk_permission_matrix(api, hr_admin, hm, recruiter, panel_user, outsider, base):
    for action, data in (("approve", {"ids": []}), ("return", {"ids": [], "comment": "x"})):
        assert_permission_matrix(
            f"{base}/bulk/{action}", "post", allowed=[hr_admin],
            denied=[hm, recruiter, panel_user, outsider], data_factory=lambda u, d=data: d,
        )  # fmt: skip
        assert_other_company_denied(api(outsider), "post", f"{base}/bulk/{action}", data)


def test_bulk_above_the_threshold_runs_in_a_worker_with_the_comment(
    api, hr_admin, hm, company, department, base, monkeypatch
):
    from core import bulk
    from core.models import JobRun

    monkeypatch.setattr(bulk, "ASYNC_THRESHOLD", 1)
    first, second = make_req(company, department, hm), make_req(company, department, hm)
    third, fourth = make_req(company, department, hm), make_req(company, department, hm)
    returned = api(hr_admin).post(
        f"{base}/bulk/return",
        {"ids": [str(first.pk), str(second.pk)], "comment": "Redo it"},
        format="json",
    )
    assert returned.status_code == 202 and returned.json()["jobRunId"]
    approved = api(hr_admin).post(
        f"{base}/bulk/approve", {"ids": [str(third.pk), str(fourth.pk)]}, format="json"
    )
    assert approved.status_code == 202
    for response in (returned, approved):
        bulk.run_bulk_job(response.json()["jobRunId"])
        assert JobRun.objects.get(pk=response.json()["jobRunId"]).state == "ok"
    first.refresh_from_db(), third.refresh_from_db()
    assert first.state == "returned" and first.decision_note == "Redo it"
    assert third.state == "approved"
    assert_event("requisitions.requisition.returned", count=2)
    assert_event("requisitions.requisition.approved", count=2)


# --- export ---


def test_export_xlsx_has_file_name_dates_and_money(api, hr_admin, company, department, hm, base):
    make_req(
        company, department, hm, number="REQ-VDTC-2026-0001", target_joining=dt.date(2027, 2, 1)
    )
    resp = api(hr_admin).get(f"{base}/export?format=xlsx")
    assert resp.status_code == 200
    disposition = resp["Content-Disposition"]
    assert disposition.startswith('attachment; filename="Requisitions_VDTC_')
    sheet = load_workbook(io.BytesIO(resp.content)).active
    header = [c.value for c in sheet[1]]
    row = {h: c.value for h, c in zip(header, sheet[2], strict=True)}
    assert row["Number"] == "REQ-VDTC-2026-0001" and row["Status"] == "Submitted"
    assert row["Budget from (₹ p.a.)"] == 400000
    assert row["Target joining"].strftime("%d-%m-%Y") == "01-02-2027"
    assert_event("export.downloaded")


def test_export_respects_filters_and_scope(api, hm, other_hm, company, department, tax, base):
    make_req(company, department, hm, role_title="Mine")
    make_req(company, tax, other_hm, role_title="Hidden")
    resp = api(hm).get(f"{base}/export?format=csv")
    text = resp.content.decode("utf-8-sig")
    assert "Mine" in text and "Hidden" not in text
    only = api(hm).get(f"{base}/export?format=csv&state=approved").content.decode("utf-8-sig")
    assert "Mine" not in only


def test_export_permission_matrix(api, hr_admin, recruiter, hm, panel_user, outsider, base):
    assert_permission_matrix(
        f"{base}/export", "get", allowed=[hr_admin, recruiter, hm], denied=[panel_user, outsider]
    )
    assert_other_company_denied(api(outsider), "get", f"{base}/export")


def test_export_neutralises_formulas(api, hr_admin, company, department, hm, base):
    make_req(company, department, hm, role_title='=HYPERLINK("http://x")')
    text = api(hr_admin).get(f"{base}/export?format=csv").content.decode("utf-8-sig")
    assert "'=HYPERLINK" in text


def test_no_session_is_401(anon_api, base):
    assert anon_api.get(base).status_code == 401
