import datetime as dt
from concurrent.futures import ThreadPoolExecutor

import pytest
from django.db import connection, connections, transaction
from django.urls import path
from django.utils import timezone
from rest_framework.response import Response

from core import ratelimit, sequences
from core.errors import RateLimited
from core.models import RateCounter, Sequence
from core.testing.asserts import assert_problem
from core.views import GlobalAPIView


class Limited(GlobalAPIView):
    throttle_classes = [ratelimit.throttle("tests-export", "3/m")]

    def get(self, request):
        return Response({"ok": True})


urlpatterns = [path("api/v1/limited", Limited.as_view())]


def in_threads(fn, workers=8):
    def run(i):
        try:
            return fn(i)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(workers) as pool:
        return list(pool.map(run, range(workers)))


# --- rate limits ---


@pytest.mark.django_db
def test_hit_counts_and_blocks_over_the_limit():
    results = [ratelimit.hit("k", limit=3, window_seconds=60, now=1000.0) for _ in range(5)]
    assert [r.allowed for r in results] == [True, True, True, False, False]
    assert [r.count for r in results] == [1, 2, 3, 4, 5]
    assert 1 <= results[-1].retry_after <= 61


@pytest.mark.django_db
def test_window_rolls_over():
    for _ in range(4):
        ratelimit.hit("k", limit=3, window_seconds=60, now=1000.0)
    assert ratelimit.hit("k", limit=3, window_seconds=60, now=1000.0 + 61).allowed is True


@pytest.mark.django_db
def test_keys_are_independent():
    for _ in range(4):
        ratelimit.hit("a", limit=3, window_seconds=60)
    assert ratelimit.hit("b", limit=3, window_seconds=60).count == 1


@pytest.mark.django_db
def test_check_or_raise():
    for _ in range(2):
        ratelimit.check_or_raise("login", limit=2, window_seconds=60)
    with pytest.raises(RateLimited) as caught:
        ratelimit.check_or_raise("login", limit=2, window_seconds=60, code="LOGIN_LOCKED")
    assert caught.value.code == "LOGIN_LOCKED" and caught.value.retry_after >= 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_hits_lose_no_counts():
    now = 5000.0
    results = in_threads(
        lambda i: [ratelimit.hit("race", limit=20, window_seconds=60, now=now) for _ in range(5)],
        workers=8,
    )
    counts = sorted(r.count for batch in results for r in batch)
    assert counts == list(range(1, 41))  # 40 hits, every count seen exactly once
    assert sum(r.allowed for batch in results for r in batch) == 20


@pytest.mark.urls(__name__)
@pytest.mark.django_db
def test_throttle_factory_returns_429_with_retry_after(api, tech_admin):
    client = api(tech_admin)
    codes = [client.get("/api/v1/limited").status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    resp = client.get("/api/v1/limited")
    assert_problem(resp, 429, "RATE_LIMITED")
    assert int(resp["Retry-After"]) >= 1


@pytest.mark.urls(__name__)
@pytest.mark.django_db
def test_throttle_is_per_user(api, tech_admin, make_user):
    for _ in range(4):
        api(tech_admin).get("/api/v1/limited")
    other = make_user(is_technical_admin=True)
    assert api(other).get("/api/v1/limited").status_code == 200


def test_parse_rate():
    assert ratelimit.parse_rate("60/m") == (60, 60)
    assert ratelimit.parse_rate("5/s") == (5, 1)
    assert ratelimit.parse_rate("10/h") == (10, 3600)


@pytest.mark.django_db
def test_purge_task_removes_only_expired_counters():
    from core.tasks import purge_ratecounters

    now = timezone.now()
    RateCounter.objects.create(bucket="old|1", count=1, expires_at=now - dt.timedelta(minutes=1))
    RateCounter.objects.create(bucket="new|1", count=1, expires_at=now + dt.timedelta(minutes=5))
    purge_ratecounters()
    assert list(RateCounter.objects.values_list("bucket", flat=True)) == ["new|1"]


# --- sequences ---


def test_financial_year():
    assert sequences.financial_year(dt.date(2026, 11, 30)) == "2026-27"
    assert sequences.financial_year(dt.date(2027, 3, 31)) == "2026-27"
    assert sequences.financial_year(dt.date(2027, 4, 1)) == "2027-28"
    assert sequences.financial_year(dt.date(2099, 6, 1)) == "2099-00"


@pytest.mark.django_db
def test_number_formats():
    on = dt.date(2026, 11, 30)
    assert sequences.application_number(company_code="vdtc", dept_code="aud", on=on) == (
        "VDTC-AUD-2026-0001"
    )
    assert sequences.application_number(company_code="VDTC", dept_code="AUD", on=on) == (
        "VDTC-AUD-2026-0002"
    )
    assert sequences.application_number(company_code="VDTC", dept_code="TAX", on=on) == (
        "VDTC-TAX-2026-0001"
    )  # per department
    assert sequences.requisition_number(company_code="VDTC", on=on) == "REQ-VDTC-2026-0001"
    assert sequences.offer_reference(company_code="VITE", on=on) == "VITE/HR/OL/2026-27/0001"
    assert sequences.offer_reference(company_code="VITE", on=on) == "VITE/HR/OL/2026-27/0002"


@pytest.mark.django_db
def test_sequences_are_independent_per_company_year_and_kind():
    a = sequences.requisition_number(company_code="VDTC", on=dt.date(2026, 5, 1))
    b = sequences.requisition_number(company_code="VITE", on=dt.date(2026, 5, 1))
    c = sequences.requisition_number(company_code="VDTC", on=dt.date(2027, 1, 1))
    assert (a, b, c) == ("REQ-VDTC-2026-0001", "REQ-VITE-2026-0001", "REQ-VDTC-2027-0001")


@pytest.mark.django_db
def test_number_grows_past_four_digits():
    Sequence.objects.create(kind="requisition", scope="VDTC:2026", value=9999)
    assert sequences.requisition_number(company_code="VDTC", on=dt.date(2026, 1, 1)) == (
        "REQ-VDTC-2026-10000"
    )


@pytest.mark.django_db
def test_financial_year_flips_at_midnight_ist_not_utc(freeze_ist):
    freeze_ist("31-03-2027 23:59")  # 18:29 UTC on 31-03
    assert sequences.ist_today() == dt.date(2027, 3, 31)
    assert sequences.offer_reference(company_code="VDTC", on=sequences.ist_today()) == (
        "VDTC/HR/OL/2026-27/0001"
    )
    freeze_ist("01-04-2027 00:00")  # 18:30 UTC on 31-03: already the new financial year in IST
    assert sequences.ist_today() == dt.date(2027, 4, 1)
    assert sequences.offer_reference(company_code="VDTC", on=sequences.ist_today()) == (
        "VDTC/HR/OL/2027-28/0001"
    )


@pytest.mark.django_db
def test_calendar_year_flips_at_midnight_ist(freeze_ist):
    freeze_ist("31-12-2026 23:59")
    assert sequences.requisition_number(company_code="VDTC", on=sequences.ist_today()) == (
        "REQ-VDTC-2026-0001"
    )
    freeze_ist("01-01-2027 00:00")  # 18:30 UTC on 31-12
    assert sequences.requisition_number(company_code="VDTC", on=sequences.ist_today()) == (
        "REQ-VDTC-2027-0001"
    )


@pytest.mark.django_db
def test_rolled_back_number_is_given_back():
    class Boom(Exception):
        pass

    with pytest.raises(Boom), transaction.atomic():
        assert sequences.next_value("requisition", "X:2026") == 1
        raise Boom
    with transaction.atomic():
        assert sequences.next_value("requisition", "X:2026") == 1


@pytest.mark.django_db(transaction=True)
def test_next_value_outside_a_transaction_is_refused():
    assert not connection.in_atomic_block
    with pytest.raises(RuntimeError):
        sequences.next_value("requisition", "X:2026")


@pytest.mark.django_db(transaction=True)
def test_sequences_never_duplicate_under_concurrent_transactions():
    def take(i):
        values = []
        for _ in range(5):
            with transaction.atomic():
                values.append(sequences.next_value("application", "VDTC:AUD:2026"))
        return values

    batches = in_threads(take, workers=8)
    flat = sorted(v for b in batches for v in b)
    assert flat == list(range(1, 41))  # no duplicates, no gaps
