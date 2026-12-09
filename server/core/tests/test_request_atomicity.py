"""Every write request is all-or-nothing (BUG-U31-03)."""

import pytest
from django.db import connection, transaction
from django.urls import path
from rest_framework.response import Response

from core import ratelimit
from core.errors import RateLimited, StateNotAllowed
from core.models import IdempotencyRecord
from core.testing.asserts import assert_problem
from core.tests.models import Widget
from core.views import CompanyAPIView

QUEUED: list[str] = []
STATE = {"explode": True}


class WriteThenFail(CompanyAPIView):
    """Writes a row, queues a job, then the step after the write fails (once)."""

    def post(self, request, company):
        Widget.objects.create(company=request.ctx.company, name="half-written")
        transaction.on_commit(lambda: QUEUED.append("job"))
        if STATE["explode"]:
            raise RuntimeError("response step failed")
        return Response({"ok": True}, 201)


class WriteThenServerErrorResponse(CompanyAPIView):
    def post(self, request, company):
        Widget.objects.create(company=request.ctx.company, name="half-written")
        return Response({"detail": "nope"}, 503)


class WriteThenRefuse(CompanyAPIView):
    """A refused attempt (4xx) still counts against the rate limit."""

    def post(self, request, company):
        ratelimit.hit("atomic-test:attempts", limit=1, window_seconds=3600)
        raise StateNotAllowed("Already done.")


class WriteThenRateLimited(CompanyAPIView):
    def post(self, request, company):
        ratelimit.hit("atomic-test:limited", limit=1, window_seconds=3600)
        raise RateLimited("Slow down.", retry_after=5)


class WriteThenDbError(CompanyAPIView):
    def post(self, request, company):
        Widget.objects.create(company=request.ctx.company, name="half-written")
        with connection.cursor() as cursor:
            cursor.execute("INSERT INTO core_ratecounter (bucket) VALUES (NULL)")  # NOT NULL breaks


class Optional(CompanyAPIView):
    atomic_writes = False

    def post(self, request, company):
        Widget.objects.create(company=request.ctx.company, name="kept")
        raise RuntimeError("boom")


urlpatterns = [
    path("api/v1/c/<slug:company>/fail", WriteThenFail.as_view()),
    path("api/v1/c/<slug:company>/five", WriteThenServerErrorResponse.as_view()),
    path("api/v1/c/<slug:company>/refuse", WriteThenRefuse.as_view()),
    path("api/v1/c/<slug:company>/limited", WriteThenRateLimited.as_view()),
    path("api/v1/c/<slug:company>/dberror", WriteThenDbError.as_view()),
    path("api/v1/c/<slug:company>/optional", Optional.as_view()),
]
pytestmark = [pytest.mark.urls(__name__), pytest.mark.django_db]


@pytest.fixture(autouse=True)
def _reset():
    QUEUED.clear()
    STATE["explode"] = True


def _post(api, user, company, tail, **extra):
    client = api(user)
    client.raise_request_exception = False
    return client.post(f"/api/v1/c/{company.slug}/{tail}", {}, **extra)


def test_exception_after_a_write_rolls_the_row_back_and_drops_the_queued_job(
    api, hr_admin, company, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True) as callbacks:
        resp = _post(api, hr_admin, company, "fail")
    assert_problem(resp, 500, "INTERNAL_ERROR")
    assert Widget.objects.count() == 0
    assert callbacks == [] and QUEUED == []


def test_a_5xx_response_also_rolls_back(api, hr_admin, company):
    resp = _post(api, hr_admin, company, "five")
    assert resp.status_code == 503
    assert Widget.objects.count() == 0


def test_database_error_rolls_back_the_earlier_rows(api, hr_admin, company):
    resp = _post(api, hr_admin, company, "dberror")
    assert resp.status_code in (409, 500)
    assert Widget.objects.count() == 0


def test_success_commits_and_the_on_commit_job_fires_after_the_commit(
    api, hr_admin, company, django_capture_on_commit_callbacks
):
    STATE["explode"] = False
    with django_capture_on_commit_callbacks(execute=True) as callbacks:
        resp = _post(api, hr_admin, company, "fail")
    assert resp.status_code == 201
    assert Widget.objects.count() == 1
    assert len(callbacks) == 2 and QUEUED == ["job"]  # the job and the commit marker


def test_a_failed_request_frees_the_idempotency_key_so_a_retry_succeeds(api, hr_admin, company):
    key = {"HTTP_IDEMPOTENCY_KEY": "key-atomic-0001"}
    assert _post(api, hr_admin, company, "fail", **key).status_code == 500
    assert IdempotencyRecord.objects.count() == 0
    STATE["explode"] = False
    retry = _post(api, hr_admin, company, "fail", **key)
    assert retry.status_code == 201
    assert Widget.objects.count() == 1  # exactly one row: the retry's, not the failed attempt's


def test_a_refused_attempt_still_counts_against_the_rate_limit(api, hr_admin, company):
    assert_problem(_post(api, hr_admin, company, "refuse"), 409, "STATE_NOT_ALLOWED")
    assert_problem(_post(api, hr_admin, company, "refuse"), 409, "STATE_NOT_ALLOWED")
    row = ratelimit.hit("atomic-test:attempts", limit=1, window_seconds=3600)
    assert row.count == 3  # both refused attempts were kept


def test_a_rate_limited_answer_keeps_its_counter(api, hr_admin, company):
    _post(api, hr_admin, company, "limited")
    resp = _post(api, hr_admin, company, "limited")
    assert resp.status_code == 429
    assert ratelimit.hit("atomic-test:limited", limit=1, window_seconds=3600).count == 3


def test_a_view_can_opt_out(api, hr_admin, company):
    resp = _post(api, hr_admin, company, "optional")
    assert resp.status_code == 500
    assert Widget.objects.count() == 1
