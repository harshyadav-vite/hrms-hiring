import datetime as dt
import io
from unittest import mock

import pytest
import structlog
from celery import current_app
from django.core.management import call_command
from django.utils import timezone
from django_celery_beat.models import IntervalSchedule, PeriodicTask

from core import jobs, registries
from core.errors import DomainError
from core.idempotency import RETENTION
from core.jobs import Schedule, enqueue_on_commit, hrms_task, tracked_job
from core.management.commands import sync_beat_schedules as sync_cmd
from core.models import FailedJob, IdempotencyRecord, JobRun
from core.testing.asserts import assert_runs_twice

pytestmark = pytest.mark.django_db

CALLS = []


@hrms_task(name="tests.record_call")
def record_call(value):
    CALLS.append(value)


@hrms_task(queue="heavy", max_retries=2, name="tests.heavy_task")
def heavy_task():
    return "done"


@pytest.fixture(autouse=True)
def _clear_calls():
    CALLS.clear()


# --- hrms_task / enqueue_on_commit ---


def test_hrms_task_defaults_and_options():
    assert record_call.queue == "default" and record_call.max_retries == 5
    assert record_call.retry_backoff is True and record_call.acks_late is True
    assert heavy_task.queue == "heavy" and heavy_task.max_retries == 2


def test_task_runs_eagerly_in_tests():
    assert heavy_task.delay().get() == "done"


def test_enqueue_on_commit_waits_for_commit(on_commit):
    with on_commit():
        enqueue_on_commit(record_call, value=1)
        assert CALLS == []  # still inside the transaction
    assert CALLS == [1]


def test_enqueue_on_commit_is_dropped_on_rollback():
    from django.db import transaction

    class Boom(Exception):
        pass

    with pytest.raises(Boom), transaction.atomic():
        enqueue_on_commit(record_call, value=2)
        raise Boom
    assert CALLS == []


def test_queues_are_declared():
    names = {q.name for q in current_app.conf.task_queues}
    assert names == {"default", "heavy", "beat"}
    assert current_app.conf.task_default_queue == "default"
    assert current_app.conf.timezone == "Asia/Kolkata"
    assert current_app.conf.broker_transport_options["global_keyprefix"].endswith(":")


# --- request id propagation ---


def test_request_id_is_added_to_published_task_headers():
    structlog.contextvars.bind_contextvars(request_id="req-123456789")
    try:
        headers: dict = {}
        jobs._add_request_id_header(headers=headers)
        assert headers == {"x_request_id": "req-123456789"}
    finally:
        structlog.contextvars.clear_contextvars()


def test_request_id_is_bound_in_the_worker():
    task = mock.Mock()
    task.name = "tests.record_call"
    task.request.x_request_id = "req-abcdef12345"
    jobs._bind_request_id(task=task, task_id="t1")
    bound = structlog.contextvars.get_contextvars()
    assert bound["request_id"] == "req-abcdef12345" and bound["task"] == "tests.record_call"
    jobs._unbind()
    assert structlog.contextvars.get_contextvars() == {}


# --- tracked_job ---


def test_tracked_job_records_ok_with_counts():
    @tracked_job("tests.nightly")
    def run():
        return {"processed": 3}

    assert run() == {"processed": 3}
    row = JobRun.objects.get(name="tests.nightly")
    assert row.state == "ok" and row.counts == {"processed": 3}
    assert row.finished_at >= row.started_at and row.error == ""


def test_tracked_job_records_failure_and_reraises():
    @tracked_job("tests.broken")
    def run():
        raise ValueError("bad row")

    with pytest.raises(ValueError):
        run()
    row = JobRun.objects.get(name="tests.broken")
    assert row.state == "failed" and "ValueError: bad row" in row.error and row.finished_at


# --- failed jobs ---


def test_exhausted_task_writes_a_redacted_failed_job_and_notifies_admins(tech_admin, company):
    calls = []
    registries.notifier.register(lambda **kw: calls.append(kw) or 1)
    try:
        sender = mock.Mock()
        sender.name = "apps.x.tasks.send"
        jobs.record_failed_job(
            sender=sender,
            task_id="abc",
            exception=RuntimeError("smtp down"),
            args=["id-1"],
            kwargs={"password": "hunter2", "message_id": "m1"},
        )
    finally:
        registries.notifier.clear()
    row = FailedJob.objects.get()
    assert row.task_name == "apps.x.tasks.send" and row.task_id == "abc"
    assert "RuntimeError: smtp down" in row.error
    assert row.args["kwargs"] == {"password": "[redacted]", "message_id": "m1"}
    assert "hunter2" not in str(row.args)
    assert len(calls) == 1
    assert calls[0]["type"] == "ops.job_failed" and calls[0]["user_ids"] == [tech_admin.id]
    assert calls[0]["company_id"] == company.id


def test_failed_job_handler_never_raises():
    jobs.record_failed_job(sender=None, task_id=None, exception=None, args=None, kwargs=None)
    with mock.patch.object(FailedJob.objects, "create", side_effect=RuntimeError("db")):
        jobs.record_failed_job(sender=mock.Mock(name="x"), task_id="1", exception=ValueError("x"))


def test_failure_signal_is_wired_to_the_handler():
    from celery.signals import task_failure

    sender = mock.Mock()
    sender.name = "tests.always_fails"
    task_failure.send(
        sender=sender, task_id="t9", exception=ValueError("nope"), args=(), kwargs={}, einfo=None
    )
    assert FailedJob.objects.filter(task_name="tests.always_fails").count() == 1


# --- core tasks ---


def test_purge_idempotency_removes_only_old_rows():
    from core.tasks import purge_idempotency

    old = timezone.now() - RETENTION - dt.timedelta(minutes=1)
    IdempotencyRecord.objects.create(
        key="k-old-0001", scope="u", method="POST", path="/", request_hash="h", created_at=old
    )
    IdempotencyRecord.objects.create(
        key="k-new-0001", scope="u", method="POST", path="/", request_hash="h"
    )
    purge_idempotency()
    assert list(IdempotencyRecord.objects.values_list("key", flat=True)) == ["k-new-0001"]
    assert JobRun.objects.get(name="core.purge_idempotency").counts == {"deleted": 1}


def test_ensure_event_partitions_task_runs_twice():
    from core.tasks import ensure_event_partitions

    ensure_event_partitions()
    ensure_event_partitions()  # nothing left to create the second time
    runs = JobRun.objects.filter(name="core.ensure_event_partitions").order_by("started_at")
    assert [r.counts["created"] for r in runs][-1] == 0


def test_runs_twice_helper_with_a_failing_second_call():
    state = {"n": 0}

    def once():
        state["n"] += 1
        if state["n"] > 1:
            raise DomainError("already", code="ALREADY_DONE")

    assert_runs_twice(once, code="ALREADY_DONE")


# --- sync_beat_schedules ---


def run_sync():
    out = io.StringIO()
    call_command("sync_beat_schedules", stdout=out)
    return out.getvalue()


def snapshot():
    return sorted(
        (
            p.name,
            p.task,
            p.queue,
            str(p.crontab) if p.crontab else None,
            p.interval.every if p.interval else None,
            p.description,
            p.enabled,
        )
        for p in PeriodicTask.objects.exclude(name__startswith="celery.")
    )


def test_core_schedules_are_created_in_ist():
    run_sync()
    names = {p.name for p in PeriodicTask.objects.all()}
    assert {
        "core.ensure_event_partitions",
        "core.purge_idempotency",
        "core.purge_ratecounters",
        "core.requeue_stale_messages",
    } <= names
    row = PeriodicTask.objects.get(name="core.purge_idempotency")
    assert str(row.crontab.timezone) == "Asia/Kolkata" and row.queue == "beat"
    assert (row.crontab.minute, row.crontab.hour) == ("30", "3")
    assert PeriodicTask.objects.get(name="core.requeue_stale_messages").interval.every == 600


def test_sync_twice_gives_the_same_rows():
    first_output = run_sync()
    before = snapshot()
    ids = set(PeriodicTask.objects.values_list("pk", flat=True))
    second_output = run_sync()
    assert snapshot() == before
    assert set(PeriodicTask.objects.values_list("pk", flat=True)) == ids
    declared = len(sync_cmd.declared_schedules())  # every app adds its own; do not hard-code
    assert f"{declared} created" in first_output
    assert "0 created, 0 updated, 0 removed" in second_output


def test_sync_updates_changes_and_removes_undeclared_rows(monkeypatch):
    run_sync()
    declared = len(sync_cmd.declared_schedules())  # all declared rows but one go, plus gone.job
    every_minute, _ = IntervalSchedule.objects.get_or_create(every=1, period="minutes")
    PeriodicTask.objects.create(name="gone.job", task="x.y", interval=every_minute)
    PeriodicTask.objects.create(
        name="celery.backend_cleanup", task="celery.backend_cleanup", interval=every_minute
    )
    specs = [
        Schedule(name="core.purge_idempotency", task="core.purge_idempotency", crontab="0 4 * * *"),
        Schedule(name="demo.daily", task="demo.run", every_seconds=3600, description="demo"),
    ]
    monkeypatch.setattr(sync_cmd, "declared_schedules", lambda: specs)
    assert f"1 created, 1 updated, {declared} removed" in run_sync()  # all other rows + gone.job
    names = set(PeriodicTask.objects.values_list("name", flat=True))
    assert names == {"core.purge_idempotency", "demo.daily", "celery.backend_cleanup"}
    assert PeriodicTask.objects.get(name="core.purge_idempotency").crontab.hour == "4"


def test_schedule_validation():
    with pytest.raises(ValueError):
        Schedule(name="a.b", task="x")
    with pytest.raises(ValueError):
        Schedule(name="a.b", task="x", crontab="* * * * *", every_seconds=5)
    with pytest.raises(ValueError):
        Schedule(name="a.b", task="x", crontab="* * *")


def test_duplicate_schedule_names_are_refused(monkeypatch):
    from django.core.management import CommandError

    spec = Schedule(name="dup.job", task="x", every_seconds=5)
    monkeypatch.setattr(
        "core.management.commands.sync_beat_schedules.import_module",
        lambda name: mock.Mock(SCHEDULES=[spec]),
    )
    with pytest.raises(CommandError, match="Duplicate"):
        sync_cmd.declared_schedules()
