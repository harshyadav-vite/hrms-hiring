"""Rate-limit counters commit on their own connection (M3): no lock held by a request's open
transaction, and a counted attempt survives a rollback.

``transaction=True`` and both aliases: the point is real commits on two connections.
"""

import threading

import pytest
from django.db import connection, connections, transaction

from core import ratelimit
from core.models import RateCounter

pytestmark = pytest.mark.django_db(transaction=True, databases=["default", "ratelimit"])

NOW = 1_700_000_030.0  # one fixed window, so every hit below lands in the same bucket


@pytest.fixture(autouse=True)
def separate_connection(settings):
    settings.RATELIMIT_DB_ALIAS = "ratelimit"
    yield
    RateCounter.objects.filter(bucket__startswith="m3-").delete()


def _hit_from_another_thread(key: str, out: list) -> None:
    try:
        out.append(ratelimit.hit(key, limit=100, window_seconds=60, now=NOW).count)
    finally:
        connections.close_all()


def test_a_bucket_is_not_locked_by_another_requests_open_transaction():
    key = "m3-shared"
    with transaction.atomic():
        assert connection.in_atomic_block
        assert ratelimit.hit(key, limit=100, window_seconds=60, now=NOW).count == 1
        # the first request is still open; a second request on the same bucket must not wait for it
        seen: list[int] = []
        thread = threading.Thread(target=_hit_from_another_thread, args=(key, seen))
        thread.start()
        thread.join(timeout=10)
        assert not thread.is_alive(), "the second hit blocked behind the open transaction"
        assert seen == [2]


def test_a_counted_attempt_survives_a_rolled_back_request():
    key = "m3-rollback"
    with pytest.raises(RuntimeError), transaction.atomic():
        ratelimit.hit(key, limit=100, window_seconds=60, now=NOW)
        raise RuntimeError("the request fails after counting")
    assert ratelimit.hit(key, limit=100, window_seconds=60, now=NOW).count == 2


def test_the_hit_uses_the_configured_alias_and_never_the_request_connection(settings):
    key = "m3-alias"
    settings.RATELIMIT_DB_ALIAS = "ratelimit"
    with transaction.atomic():
        ratelimit.hit(key, limit=100, window_seconds=60, now=NOW)
        # not yet visible to the request's own transaction? it is committed on the other connection,
        # so a read on the default connection sees it (READ COMMITTED)
        assert RateCounter.objects.filter(bucket__startswith=f"{key}|").count() == 1
    assert connections["ratelimit"].in_atomic_block is False
