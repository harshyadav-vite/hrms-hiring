"""Object level checks beyond the route sweep (U18, priority 2 "BOLA").

The sweep in ``test_company_scoping`` covers every route with one id. These cover what a route
sweep cannot see: bulk actions with foreign ids or a foreign filter, a row of one master list
named through another list's URL, the technical admin reaching company A's rows through company
B's slug, import batches across companies, and stale writes.
"""

from __future__ import annotations

from apps.masters.models import Department, Location
from core.models import Event


def _dept_active(company, dept_id) -> bool:
    return Department.objects.get(pk=dept_id, company=company).status == "active"


def test_bulk_deactivate_with_another_companys_ids_touches_nothing(
    api, outsider, co_a, co_b, co_a_objects
):
    """The bulk row function only acts inside the caller's scoped queryset: company A's row is a
    per-row NOT_FOUND for company B's HR admin and stays active; company B's own row goes."""
    own = Department.objects.create(company=co_b, name="Own", code="OWN")
    body = {"ids": [co_a_objects["departments"], str(own.pk)], "reason": "Cleanup run"}
    resp = api(outsider).post(
        "/api/v1/c/vite/masters/departments/bulk/deactivate", body, format="json"
    )
    assert resp.status_code in (200, 207), resp.content
    results = {r["id"]: r for r in resp.json()["results"]}
    assert results[co_a_objects["departments"]]["ok"] is False
    assert results[co_a_objects["departments"]].get("code") == "NOT_FOUND"
    assert _dept_active(co_a, co_a_objects["departments"]), "company A's row must not change"
    assert results[str(own.pk)]["ok"] is True


def test_bulk_filter_is_scoped_to_the_callers_company(api, outsider, co_a, co_b, department):
    """``department`` (company A) is named "Audit", like company B's row below. A search filter
    from company B's bulk action must only ever reach company B's rows."""
    Department.objects.create(company=co_b, name="Audit", code="AUD")
    resp = api(outsider).post(
        "/api/v1/c/vite/masters/departments/bulk/deactivate",
        {"filter": {"search": "Audit"}, "reason": "Cleanup run"},
        format="json",
    )
    assert resp.status_code in (200, 207), resp.content
    assert _dept_active(co_a, department.pk), "the same name in company A must not be touched"
    assert Department.objects.get(company=co_b, code="AUD").status == "inactive"


def test_a_row_of_one_master_list_is_not_found_through_another_list(
    api, hr_admin, co_a, co_a_objects
):
    """A location's id under the departments URL is simply not a department."""
    resp = api(hr_admin).get(
        f"/api/v1/c/{co_a.slug}/masters/departments/{co_a_objects['locations']}"
    )
    assert resp.status_code == 404
    assert resp.json()["code"] == "NOT_FOUND"
    assert Location.objects.filter(pk=co_a_objects["locations"]).exists()


def test_the_technical_admin_cannot_reach_a_row_through_the_wrong_company(
    api, tech_admin, co_b, co_a_objects
):
    """Technical admins read every company, but only through the company that owns the row."""
    client = api(tech_admin)
    assert (
        client.get(
            f"/api/v1/c/{co_b.slug}/masters/departments/{co_a_objects['departments']}"
        ).status_code
        == 404
    )
    assert client.get(f"/api/v1/c/{co_b.slug}/senders/{co_a_objects['senders']}").status_code == 404
    assert (
        client.get(f"/api/v1/c/{co_b.slug}/documents/{co_a_objects['documents']}/view").status_code
        == 404
    )


def test_a_stale_master_edit_is_refused(api, hr_admin, co_a, co_a_objects):
    client = api(hr_admin)
    url = f"/api/v1/c/{co_a.slug}/masters/departments/{co_a_objects['departments']}"
    current = client.get(url).json()
    stale = "2001-01-01T00:00:00Z"
    resp = client.patch(url, {"name": "Stale write", "expectedUpdatedAt": stale}, format="json")
    assert resp.status_code == 409
    assert resp.json()["code"] == "STALE_WRITE"
    fresh = client.patch(
        url, {"name": "Fresh write", "expectedUpdatedAt": current["updatedAt"]}, format="json"
    )
    assert fresh.status_code == 200, fresh.content
    assert Department.objects.get(pk=co_a_objects["departments"]).name == "Fresh write"


def test_an_import_batch_cannot_be_committed_from_another_company(
    api, hr_admin, outsider, co_a, co_b
):
    """A batch belongs to the company and the user who validated it. Company A's batch id under
    company B's commit URL is not found, for its own creator too."""
    rows = [{"name": "Batch Dept", "code": "BAT"}]
    validated = api(hr_admin).post(
        f"/api/v1/c/{co_a.slug}/imports/departments/validate",
        {"filename": "u18-batch.xlsx", "rows": rows},
        format="json",
    )
    assert validated.status_code == 200, validated.content
    batch_id = validated.json()["batchId"]

    cross = api(outsider).post(
        f"/api/v1/c/{co_b.slug}/imports/departments/commit",
        {"batchId": batch_id, "rowIndexes": [0]},
        format="json",
    )
    assert cross.status_code == 404, cross.content
    assert cross.json()["code"] == "NOT_FOUND"
    assert not Department.objects.filter(company=co_a, code="BAT").exists()
    assert not Event.objects.filter(event_type="import.committed", company=co_b).exists()


# --- notifications belong to one user -------------------------------------------------------


def test_a_notification_of_another_user_cannot_be_read_or_marked(api, hr_admin, recruiter, co_a):
    """The bell lists only the signed-in user's notifications, and marking one read is a 404 for
    anyone else: the other user's row stays unread."""
    from apps.notifications.models import Notification
    from apps.notifications.services.notify import notify

    notify(
        company_id=co_a.pk,
        user_ids=[hr_admin.pk],
        type="requisition.awaiting_approval",
        title="Approve the requisition",
        link="/c/vdtc/requisitions",
    )
    note = Notification.objects.get(user=hr_admin)

    listing = api(recruiter).get("/api/v1/notifications").json()
    assert all(item["id"] != str(note.pk) for item in listing["results"])

    resp = api(recruiter).post(f"/api/v1/notifications/{note.pk}/read", format="json")
    assert resp.status_code == 404
    assert resp.json()["code"] == "NOT_FOUND"
    note.refresh_from_db()
    assert note.read_at is None
