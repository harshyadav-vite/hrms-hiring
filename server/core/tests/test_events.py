import datetime as dt

import pytest
from django.db import DatabaseError, connection, transaction
from django.urls import path
from rest_framework.response import Response

from core import events
from core.base_models import diff_changed
from core.event_partitions import ensure_partitions, month_start, partition_name
from core.events import describe, history_for, record_event
from core.models import Event
from core.testing.asserts import assert_event
from core.views import CompanyAPIView


class Writes(CompanyAPIView):
    """Records its own event."""

    def post(self, request, company):
        record_event(event_type="tests.thing.created", request=request, payload={"n": 1})
        return Response({"ok": True}, status=201)


class Silent(CompanyAPIView):
    """A write that forgot to record an event: the safety net must."""

    def post(self, request, company):
        return Response({"ok": True}, status=201)


class Fails(CompanyAPIView):
    def post(self, request, company):
        return Response({"detail": "no"}, status=400)


class Reads(CompanyAPIView):
    def get(self, request, company):
        return Response({"ok": True})


urlpatterns = [
    path("api/v1/c/<slug:company>/writes", Writes.as_view()),
    path("api/v1/c/<slug:company>/silent", Silent.as_view()),
    path("api/v1/c/<slug:company>/fails", Fails.as_view()),
    path("api/v1/c/<slug:company>/reads", Reads.as_view()),
]
pytestmark = [pytest.mark.urls(__name__), pytest.mark.django_db]


def only_event(**filters):
    rows = list(Event.objects.filter(**filters))
    assert len(rows) == 1, rows
    return rows[0]


# --- append-only trigger (A02) -------------------------------------------------------------------


def test_update_and_delete_are_refused_by_the_database(company):
    record_event(event_type="tests.thing.created", company=company)
    event = only_event(event_type="tests.thing.created")
    with pytest.raises(DatabaseError, match="append-only"), transaction.atomic():
        Event.objects.filter(pk=event.pk).update(event_type="tests.thing.hacked")
    with pytest.raises(DatabaseError, match="append-only"), transaction.atomic():
        Event.objects.filter(pk=event.pk).delete()
    with pytest.raises(DatabaseError, match="append-only"), transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("UPDATE core_event SET actor_label = 'x'")
    with pytest.raises(DatabaseError, match="append-only"), transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM core_event")
    assert Event.objects.get(pk=event.pk).event_type == "tests.thing.created"


def test_trigger_covers_every_partition(company):
    ensure_partitions(dt.date(2031, 5, 3), months_ahead=1)
    row = Event(event_type="tests.x.y", occurred_at=dt.datetime(2031, 5, 10, tzinfo=dt.UTC))
    row.save(force_insert=True)
    with pytest.raises(DatabaseError, match="append-only"), transaction.atomic():
        Event.objects.filter(pk=row.pk).update(event_type="changed")


# --- record_event ---------------------------------------------------------------------------------


def test_event_inside_a_rolled_back_transaction_disappears(company):
    class Boom(Exception):
        pass

    with pytest.raises(Boom), transaction.atomic():
        record_event(event_type="tests.thing.created", company=company)
        assert Event.objects.filter(event_type="tests.thing.created").count() == 1
        raise Boom
    assert Event.objects.filter(event_type="tests.thing.created").count() == 0


def test_audit_failure_does_not_break_the_caller(company, monkeypatch):
    def broken(self, *args, **kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(Event, "save", broken)
    from structlog.testing import capture_logs

    with capture_logs() as logs, transaction.atomic():
        assert record_event(event_type="tests.thing.created", company=company) is None
        company.name = "Still works"
        company.save()  # the caller's transaction is intact
    assert any(r["event"] == "events.write_failed" for r in logs)
    company.refresh_from_db()
    assert company.name == "Still works"


def test_payload_is_redacted_and_json_safe(company):
    record_event(
        event_type="tests.thing.created",
        company=company,
        payload={
            "password": "hunter2",
            "nested": {"token": "abc", "keep": 1},
            "when": dt.datetime(2026, 11, 30, 9, tzinfo=dt.UTC),
            "company_name": "kept",
            "pan": "ABCDE1234F",
        },
    )
    payload = only_event(event_type="tests.thing.created").payload
    assert payload["password"] == "[redacted]" and payload["pan"] == "[redacted]"
    assert payload["nested"] == {"token": "[redacted]", "keep": 1}
    assert payload["when"] == "2026-11-30T09:00:00Z" and payload["company_name"] == "kept"


def test_amount_is_redacted_only_for_salary_subjects(company):
    record_event(event_type="tests.thing.created", company=company, payload={"amount": 5})
    record_event(
        event_type="interviews.salary.forwarded",
        company=company,
        subject_type="interviews.negotiatedsalary",
        payload={"amount": 900000, "basis": "per_annum"},
    )
    assert only_event(event_type="tests.thing.created").payload["amount"] == 5
    salary = only_event(event_type="interviews.salary.forwarded").payload
    assert salary == {"amount": "[redacted]", "basis": "per_annum"}


def test_subject_defaults_and_company_from_subject(company):
    record_event(event_type="companies.company.updated", subject=company, actor=None)
    event = only_event(event_type="companies.company.updated")
    assert event.subject_type == "companies.company" and event.subject_id == company.id
    assert event.actor_id is None and event.actor_label == "System" and event.source == "system"


def test_event_through_a_request_captures_context(api, hr_admin, company):
    client = api(hr_admin)
    resp = client.post(
        f"/api/v1/c/{company.slug}/writes",
        {},
        HTTP_X_REQUEST_ID="req-abcdef123456",
        HTTP_USER_AGENT="pytest-agent",
        REMOTE_ADDR="203.0.113.7",
    )
    assert resp.status_code == 201
    event = only_event(event_type="tests.thing.created")
    assert event.actor_id == hr_admin.id and event.actor_label == hr_admin.full_name
    assert event.company_id == company.id and event.source == "api"
    assert event.request_id == "req-abcdef123456" and event.user_agent == "pytest-agent"
    assert event.ip == "203.0.113.7" and event.session_id == client.session_obj.id
    assert event.is_privileged is False and event.payload == {"n": 1}


def test_ip_honours_the_trusted_proxy_chain(api, hr_admin, company, settings):
    settings.TRUSTED_PROXY_COUNT = 1
    api(hr_admin).post(
        f"/api/v1/c/{company.slug}/writes",
        {},
        REMOTE_ADDR="10.0.0.2",
        HTTP_X_FORWARDED_FOR="6.6.6.6, 198.51.100.9",
    )
    assert only_event(event_type="tests.thing.created").ip == "198.51.100.9"


def test_technical_admin_events_are_privileged(api, tech_admin, company):
    api(tech_admin).post(f"/api/v1/c/{company.slug}/writes", {})
    assert only_event(event_type="tests.thing.created").is_privileged is True


# --- history and describe -------------------------------------------------------------------------


def test_history_for_lists_newest_first_with_changes(company, hr_admin):
    for old, new in [("A", "B"), ("B", "C")]:
        record_event(
            event_type="companies.company.updated",
            subject=company,
            actor=hr_admin,
            payload=diff_changed({"name": old}, {"name": new}),
        )
    items = history_for(subject_type="companies.company", subject_id=company.id)
    assert [i["changes"]["name"]["after"] for i in items] == ["C", "B"]
    assert items[0]["actorLabel"] == hr_admin.full_name
    assert (
        items[0]["occurredAt"].endswith("Z")
        and items[0]["eventType"] == "companies.company.updated"
    )
    assert (
        history_for(subject_type="companies.company", subject_id=company.id, limit=1)[:1]
        == items[:1]
    )


def test_history_for_is_scoped_by_company(company, other_company):
    record_event(event_type="x.y.z", subject_type="x.y", subject_id=company.id, company=company)
    assert history_for(subject_type="x.y", subject_id=company.id, company_id=company.id)
    assert not history_for(subject_type="x.y", subject_id=company.id, company_id=other_company.id)


def test_describe_uses_labels_and_falls_back(monkeypatch):
    monkeypatch.setattr(
        events,
        "_labels_cache",
        {"requisitions.requisition.approved": "Approved requisition {number}"},
    )
    assert (
        describe(
            {"event_type": "requisitions.requisition.approved", "payload": {"number": "REQ-1"}}
        )
        == "Approved requisition REQ-1"
    )
    assert (
        describe({"event_type": "requisitions.requisition.approved", "payload": {}})
        == "Approved requisition ?"
    )  # a missing field never breaks the timeline
    assert describe({"event_type": "jobs.job_post.paused", "payload": {}}) == "Job post paused"


def test_core_labels_are_known():
    events.reset_labels_cache()
    assert describe({"event_type": "document.viewed", "payload": {"filename": "cv.pdf"}}) == (
        "Viewed file cv.pdf"
    )


# --- partitions ---


def partition_of(event_id):
    with connection.cursor() as cursor:
        cursor.execute("SELECT tableoid::regclass::text FROM core_event WHERE id = %s", [event_id])
        return cursor.fetchone()[0]


def test_initial_partitions_cover_current_and_next_two_months():
    today = dt.datetime.now(dt.UTC).date()
    with connection.cursor() as cursor:
        for offset in range(3):
            cursor.execute("SELECT to_regclass(%s)", [partition_name(month_start(today, offset))])
            assert cursor.fetchone()[0] is not None
        cursor.execute("SELECT to_regclass('core_event_default')")
        assert cursor.fetchone()[0] is not None


def test_events_land_in_their_month_partition_and_default_catches_the_rest(company):
    today = dt.datetime.now(dt.UTC).date()
    now_event = Event(event_type="a.b.c")
    now_event.save(force_insert=True)
    assert partition_of(now_event.id) == partition_name(month_start(today))
    old = Event(event_type="a.b.c", occurred_at=dt.datetime(2001, 1, 1, tzinfo=dt.UTC))
    old.save(force_insert=True)
    assert partition_of(old.id) == "core_event_default"


def test_ensure_partitions_is_idempotent_and_creates_ahead():
    today = dt.date(2032, 1, 20)
    first = ensure_partitions(today, months_ahead=3)
    assert first == [
        "core_event_2032_01",
        "core_event_2032_02",
        "core_event_2032_03",
        "core_event_2032_04",
    ]
    assert ensure_partitions(today, months_ahead=3) == []  # runs twice: nothing new
    row = Event(event_type="a.b.c", occurred_at=dt.datetime(2032, 4, 30, 23, 0, tzinfo=dt.UTC))
    row.save(force_insert=True)
    assert partition_of(row.id) == "core_event_2032_04"
    row2 = Event(event_type="a.b.c", occurred_at=dt.datetime(2032, 5, 1, 0, 0, tzinfo=dt.UTC))
    row2.save(force_insert=True)
    assert partition_of(row2.id) == "core_event_default"


def test_month_helpers():
    assert month_start(dt.date(2026, 11, 30), 2) == dt.date(2027, 1, 1)
    assert month_start(dt.date(2026, 12, 5)) == dt.date(2026, 12, 1)
    assert partition_name(dt.date(2027, 1, 1)) == "core_event_2027_01"


# --- audit safety net ---


def test_safety_net_records_api_mutation_for_a_silent_write(api, hr_admin, company):
    api(hr_admin).post(f"/api/v1/c/{company.slug}/silent", {})
    event = only_event(event_type="api.mutation")
    assert event.actor_id == hr_admin.id and event.company_id == company.id
    assert event.payload["method"] == "POST" and event.payload["status"] == 201
    assert event.payload["path"].endswith("/silent")


def test_safety_net_stays_quiet_when_the_view_recorded_its_own_event(api, hr_admin, company):
    api(hr_admin).post(f"/api/v1/c/{company.slug}/writes", {})
    assert_event("tests.thing.created")
    assert_event("api.mutation", count=0)


def test_safety_net_ignores_reads_and_failed_writes(api, hr_admin, company):
    client = api(hr_admin)
    client.get(f"/api/v1/c/{company.slug}/reads")
    assert client.post(f"/api/v1/c/{company.slug}/fails", {}).status_code == 400
    assert_event("api.mutation", count=0)


def test_safety_net_does_not_record_idempotent_replays(api, hr_admin, company):
    client = api(hr_admin)
    kw = {"HTTP_IDEMPOTENCY_KEY": "same-key-12345"}
    client.post(f"/api/v1/c/{company.slug}/silent", {}, **kw)
    second = client.post(f"/api/v1/c/{company.slug}/silent", {}, **kw)
    assert second["Idempotent-Replay"] == "true"
    assert_event("api.mutation", count=1)
