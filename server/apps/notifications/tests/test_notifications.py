import datetime as dt

import pytest
from django.conf import settings
from django.core import mail

from apps.notifications.models import Notification, NotificationPreference
from apps.notifications.selectors import users_with_permission
from apps.notifications.services.notify import notify
from apps.notifications.types import NOTIFICATION_TYPES
from core import registries
from core.models import OutboundMessage
from core.testing.asserts import assert_problem

pytestmark = pytest.mark.django_db

LIST = "/api/v1/notifications"


def tell(company, users, **kw):
    kw.setdefault("type", "job.awaiting_review")
    kw.setdefault("title", "A job needs review")
    return notify(company_id=company.id, user_ids=[u.id for u in users], **kw)


def test_notification_types_match_the_contract():
    assert NOTIFICATION_TYPES == {
        "requisition.awaiting_approval", "requisition.decided", "job.awaiting_review",
        "job.review_decided", "interview.declined", "documents.submitted", "offer.accepted",
        "offer.declined", "salary.forwarded", "job.openings_filled", "export.ready",
        "import.done", "ops.job_failed", "blacklist.open_applications",
    }  # fmt: skip


def test_notify_creates_rows_and_an_email_by_default(company, hr_admin, recruiter, on_commit):
    with on_commit():
        assert tell(company, [hr_admin, recruiter], body="Please look", link="/c/vdtc/jobs/1") == 2
    assert Notification.objects.count() == 2
    assert len(mail.outbox) == 2
    sent = mail.outbox[0]
    assert sent.subject == "A job needs review" and "Please look" in sent.body
    assert (
        f"{settings.PUBLIC_URL}/c/vdtc/jobs/1"
        in sent.alternatives[0][0]  # PUBLIC_URL comes from .env
    )
    row = OutboundMessage.objects.first()
    assert row.email_type == "staff_notification" and row.company_id == company.id


def test_preference_off_creates_the_row_but_no_email(company, hr_admin, recruiter, mail_outbox):
    NotificationPreference.objects.create(user=hr_admin, type="job.awaiting_review", email=False)
    assert tell(company, [hr_admin, recruiter]) == 2
    assert Notification.objects.filter(user=hr_admin).count() == 1  # still in the bell
    assert [m.recipient_user_id for m in mail_outbox] == [recruiter.id]


def test_preference_for_one_type_does_not_affect_another(company, hr_admin, mail_outbox):
    NotificationPreference.objects.create(user=hr_admin, type="offer.accepted", email=False)
    tell(company, [hr_admin])
    assert len(mail_outbox) == 1


def test_dedupe_key_notifies_once(company, hr_admin):
    assert tell(company, [hr_admin], dedupe_key="job:1:review") == 1
    assert tell(company, [hr_admin], dedupe_key="job:1:review") == 0
    assert Notification.objects.count() == 1 and OutboundMessage.objects.count() == 1


def test_inactive_and_unknown_users_are_skipped(company, hr_admin, recruiter):
    recruiter.status = "inactive"
    recruiter.save()
    assert (
        notify(
            company_id=company.id,
            user_ids=[hr_admin.id, recruiter.id, "00000000-0000-7000-8000-000000000000"],
            type="job.awaiting_review",
            title="x",
        )
        == 1
    )


def test_unknown_type_is_a_programming_error(company, hr_admin):
    with pytest.raises(ValueError):
        tell(company, [hr_admin], type="made.up")


def test_core_reaches_notify_through_the_registry(company, hr_admin):
    assert (
        registries.notifier.notify(
            company_id=company.id, user_ids=[hr_admin.id], type="export.ready", title="Ready"
        )
        == 1
    )


def test_users_with_permission_covers_roles_and_technical_admins(
    company, other_company, hr_admin, recruiter, hiring_manager, tech_admin, outsider, make_user
):
    manage = users_with_permission(company.id, "masters.manage")
    assert set(manage) == {
        hr_admin.id,
        tech_admin.id,
    }  # recruiter and HM lack it; outsider is elsewhere
    view = users_with_permission(company.id, "masters.view")
    assert {hr_admin.id, recruiter.id, hiring_manager.id, tech_admin.id} <= set(view)
    assert outsider.id not in view
    assert outsider.id in users_with_permission(other_company.id, "masters.manage")
    gone = make_user(company=company, roles=["hr_admin"])
    gone.status = "inactive"
    gone.save()
    assert gone.id not in users_with_permission(company.id, "masters.manage")


# --- endpoints ----------------------------------------------------------------------------------------


@pytest.fixture
def three(company, other_company, hr_admin):
    base = dt.datetime(2026, 11, 1, tzinfo=dt.UTC)
    # explicit times: Windows clocks tick too coarsely to order by insert
    rows = ((company, "one"), (other_company, "two"), (company, "three"))
    for day, (company_, title) in enumerate(rows):
        note = Notification.objects.create(
            company=company_, user=hr_admin, type="export.ready", title=title
        )
        Notification.objects.filter(pk=note.pk).update(created_at=base + dt.timedelta(days=day))


def test_list_payload_shape_and_newest_first(api, hr_admin, three):
    body = api(hr_admin).get(LIST).json()
    assert body["count"] == 3 and body["nextCursor"] is None
    first = body["results"][0]
    assert set(first) == {
        "id",
        "companySlug",
        "type",
        "title",
        "body",
        "link",
        "createdAt",
        "readAt",
    }
    assert (
        first["title"] == "three" and first["readAt"] is None and first["createdAt"].endswith("Z")
    )
    assert {r["companySlug"] for r in body["results"]} == {
        "vdtc",
        "vite",
    }  # the bell spans companies


def test_list_is_scoped_to_the_user_only(api, hr_admin, recruiter, three):
    assert api(recruiter).get(LIST).json() == {
        "results": [], "nextCursor": None, "prevCursor": None, "count": 0,
    }  # fmt: skip
    assert api(recruiter).get("/api/v1/notifications/unread-count").json() == {"count": 0}


def test_unread_filter_and_count(api, hr_admin, three):
    client = api(hr_admin)
    note = Notification.objects.filter(user=hr_admin).first()
    assert client.post(f"{LIST}/{note.id}/read").status_code == 204
    assert client.get(f"{LIST}?unread=true").json()["count"] == 2
    assert client.get(LIST).json()["count"] == 3
    assert client.get(f"{LIST}/unread-count").json() == {"count": 2}


def test_mark_read_is_idempotent_and_keeps_the_first_time(api, hr_admin, three):
    client = api(hr_admin)
    note = Notification.objects.filter(user=hr_admin).first()
    client.post(f"{LIST}/{note.id}/read")
    first = Notification.objects.get(pk=note.pk).read_at
    assert client.post(f"{LIST}/{note.id}/read").status_code == 204
    assert Notification.objects.get(pk=note.pk).read_at == first


def test_cannot_read_someone_elses_notification(api, recruiter, hr_admin, three):
    note = Notification.objects.filter(user=hr_admin).first()
    assert_problem(api(recruiter).post(f"{LIST}/{note.id}/read"), 404, "NOT_FOUND")
    assert Notification.objects.get(pk=note.pk).read_at is None


def test_read_all_only_touches_own_rows(api, hr_admin, recruiter, company, three):
    Notification.objects.create(company=company, user=recruiter, type="export.ready", title="r")
    assert api(hr_admin).post(f"{LIST}/read-all").json() == {"updated": 3}
    assert api(hr_admin).get(f"{LIST}/unread-count").json() == {"count": 0}
    assert api(recruiter).get(f"{LIST}/unread-count").json() == {"count": 1}
    assert api(hr_admin).post(f"{LIST}/read-all").json() == {
        "updated": 0
    }  # runs twice: nothing more


def test_list_is_paginated(api, hr_admin, company):
    for i in range(30):
        Notification.objects.create(
            company=company, user=hr_admin, type="export.ready", title=f"n{i}"
        )
    page = api(hr_admin).get(f"{LIST}?pageSize=25").json()
    assert len(page["results"]) == 25 and page["nextCursor"] and page["count"] == 30
    rest = api(hr_admin).get(f"{LIST}?pageSize=25&cursor={page['nextCursor']}").json()
    assert len(rest["results"]) == 5 and rest["nextCursor"] is None


def test_endpoints_need_sign_in(anon_api):
    for url in (LIST, f"{LIST}/unread-count", f"{LIST}/preferences"):
        assert_problem(anon_api.get(url), 401, "NOT_AUTHENTICATED")
    assert_problem(anon_api.post(f"{LIST}/read-all"), 401, "NOT_AUTHENTICATED")


def test_preferences_default_to_on_and_can_be_changed(api, hr_admin):
    client = api(hr_admin)
    body = client.get(f"{LIST}/preferences").json()
    prefs = {p["type"]: p for p in body["preferences"]}
    assert set(prefs) == NOTIFICATION_TYPES and all(p["email"] for p in prefs.values())
    assert prefs["export.ready"]["label"]
    resp = client.put(
        f"{LIST}/preferences",
        {"preferences": [{"type": "export.ready", "email": False}]},
        format="json",
    )
    assert resp.status_code == 200
    changed = {p["type"]: p["email"] for p in resp.json()["preferences"]}
    assert changed["export.ready"] is False and changed["offer.accepted"] is True
    assert NotificationPreference.objects.filter(user=hr_admin).count() == 1
    client.put(
        f"{LIST}/preferences",
        {"preferences": [{"type": "export.ready", "email": True}]},
        format="json",
    )
    assert NotificationPreference.objects.get(user=hr_admin).email is True  # upsert, no duplicate


def test_preferences_are_per_user_and_validated(api, hr_admin, recruiter):
    api(hr_admin).put(
        f"{LIST}/preferences",
        {"preferences": [{"type": "export.ready", "email": False}]},
        format="json",
    )
    other = {
        p["type"]: p["email"]
        for p in api(recruiter).get(f"{LIST}/preferences").json()["preferences"]
    }
    assert other["export.ready"] is True
    bad = api(hr_admin).put(
        f"{LIST}/preferences", {"preferences": [{"type": "nope", "email": False}]}, format="json"
    )
    assert_problem(bad, 400, "VALIDATION_ERROR")
    assert "preferences.0.type" in "".join(bad.json()["fieldErrors"]) or bad.json()["fieldErrors"]
