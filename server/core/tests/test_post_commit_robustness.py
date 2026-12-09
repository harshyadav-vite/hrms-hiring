"""After the commit: a broker or hook failure never turns a committed request into a retryable 500
(M1/L5), and the wrapper really commits and rolls back at top level (L8).

These tests use ``transaction=True`` so the request transaction is the outermost one.
"""

import threading

import pytest
from django.db import connection, connections, transaction
from django.urls import path
from rest_framework.response import Response

from core.jobs import enqueue_on_commit
from core.models import FailedJob, IdempotencyRecord
from core.tests.models import Widget
from core.views import CompanyAPIView


class DeadBroker:
    """Stands in for a Celery task whose broker is down."""

    name = "core.tests.dead_broker_task"

    def __init__(self) -> None:
        self.calls = 0

    def delay(self, **_kwargs):
        self.calls += 1
        raise ConnectionError("broker unreachable")


BROKER = DeadBroker()


class WriteAndEnqueue(CompanyAPIView):
    def post(self, request, company):
        widget = Widget.objects.create(company=request.ctx.company, name="queued")
        enqueue_on_commit(BROKER, widget_id=str(widget.pk))
        return Response({"id": str(widget.pk)}, 201)


class WriteThenBrokenHook(CompanyAPIView):
    """A plain on_commit hook that raises after the commit (not wrapped by the project helper)."""

    def post(self, request, company):
        Widget.objects.create(company=request.ctx.company, name="committed")
        transaction.on_commit(lambda: 1 / 0)
        return Response({"ok": True}, 201)


class WriteThenFail(CompanyAPIView):
    def post(self, request, company):
        Widget.objects.create(company=request.ctx.company, name="doomed")
        raise RuntimeError("after the write")


class WriteOk(CompanyAPIView):
    def post(self, request, company):
        Widget.objects.create(company=request.ctx.company, name="kept")
        return Response({"ok": True}, 201)


urlpatterns = [
    path("api/v1/c/<slug:company>/enqueue", WriteAndEnqueue.as_view()),
    path("api/v1/c/<slug:company>/hook", WriteThenBrokenHook.as_view()),
    path("api/v1/c/<slug:company>/fail", WriteThenFail.as_view()),
    path("api/v1/c/<slug:company>/ok", WriteOk.as_view()),
]
pytestmark = [pytest.mark.urls(__name__), pytest.mark.django_db(transaction=True)]


def _post(api, user, company, tail, key):
    client = api(user)
    client.raise_request_exception = False
    return client.post(f"/api/v1/c/{company.slug}/{tail}", {}, HTTP_IDEMPOTENCY_KEY=key)


def _widgets_seen_by_another_connection() -> int:
    """Count rows from a second connection: only committed rows are visible to it."""
    seen: list[int] = []

    def work():
        try:
            seen.append(Widget.objects.count())
        finally:
            connections.close_all()

    thread = threading.Thread(target=work)
    thread.start()
    thread.join()
    return seen[0]


def test_a_broker_failure_after_the_commit_still_answers_the_real_status(api, hr_admin, company):
    BROKER.calls = 0
    resp = _post(api, hr_admin, company, "enqueue", "key-broker-0001")
    assert resp.status_code == 201, resp.content
    assert Widget.objects.count() == 1
    failed = FailedJob.objects.get(task_name=BROKER.name)
    assert "ConnectionError" in failed.error and failed.args["kwargs"]["widget_id"]
    # the committed answer is stored: a retry replays it instead of writing again
    retry = _post(api, hr_admin, company, "enqueue", "key-broker-0001")
    assert retry.status_code == 201 and retry["Idempotent-Replay"] == "true"
    assert Widget.objects.count() == 1 and BROKER.calls == 1


def test_a_hook_that_raises_after_the_commit_keeps_the_idempotency_key(api, hr_admin, company):
    resp = _post(api, hr_admin, company, "hook", "key-hook-00001")
    assert resp.status_code == 500
    assert Widget.objects.count() == 1  # the write is durable
    record = IdempotencyRecord.objects.get(key="key-hook-00001")
    assert record.status_code == 500 and record.state == IdempotencyRecord.STATE_DONE
    retry = _post(api, hr_admin, company, "hook", "key-hook-00001")
    assert retry["Idempotent-Replay"] == "true"
    assert Widget.objects.count() == 1  # not written twice


def test_a_rolled_back_request_still_frees_its_key(api, hr_admin, company):
    resp = _post(api, hr_admin, company, "fail", "key-fail-00001")
    assert resp.status_code == 500
    assert Widget.objects.count() == 0
    assert not IdempotencyRecord.objects.filter(key="key-fail-00001").exists()


def test_the_wrapper_really_commits_and_really_rolls_back_at_top_level(api, hr_admin, company):
    """L8: another connection sees the row only after a real commit, and never after a rollback."""
    assert not connection.in_atomic_block  # a real top-level transaction, not a test savepoint
    assert _post(api, hr_admin, company, "fail", "key-real-00001").status_code == 500
    assert _widgets_seen_by_another_connection() == 0
    assert _post(api, hr_admin, company, "ok", "key-real-00002").status_code == 201
    assert _widgets_seen_by_another_connection() == 1
