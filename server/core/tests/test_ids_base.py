import datetime as dt
import decimal
import time
import uuid

import pytest

from core.base_models import check_unchanged, diff_changed, snapshot
from core.errors import StaleWrite
from core.ids import uuid7, uuid7_timestamp_ms
from core.tests.models import Widget


def test_uuid7_shape_and_time():
    before = int(time.time() * 1000)
    value = uuid7()
    after = int(time.time() * 1000)
    assert isinstance(value, uuid.UUID)
    assert value.version == 7
    assert value.variant == uuid.RFC_4122
    assert before - 1 <= uuid7_timestamp_ms(value) <= after + 1


def test_uuid7_is_strictly_increasing_even_within_one_millisecond():
    ids = [uuid7() for _ in range(20000)]
    assert len(set(ids)) == len(ids)
    assert ids == sorted(ids)
    assert [str(i) for i in ids] == sorted(str(i) for i in ids)  # text order = time order


def test_uuid7_survives_clock_stepping_back(monkeypatch):
    first = uuid7()
    monkeypatch.setattr(time, "time_ns", lambda: 1_000_000_000)  # far in the past
    second = uuid7()
    assert second > first


def test_uuid7_is_unique_across_threads():
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(8) as pool:
        batches = list(pool.map(lambda _: [uuid7() for _ in range(2000)], range(8)))
    flat = [i for b in batches for i in b]
    assert len(set(flat)) == len(flat)


@pytest.fixture
def widget(db):
    from apps.companies.models import Company

    company = Company.objects.create(name="Acme", slug="acme", code="ACME")
    return Widget.objects.create(
        company=company, name="One", qty=3, price=decimal.Decimal("9.50"),
        due_at=dt.datetime(2026, 11, 30, 9, 0, tzinfo=dt.UTC), born_on=dt.date(2026, 1, 2),
    )  # fmt: skip


def test_base_model_defaults(widget):
    assert widget.id.version == 7
    assert widget.created_at and widget.updated_at
    assert widget.created_by_id is None and widget.status == "active"
    assert widget.deactivated_at is None and widget.deactivation_reason == ""


def test_snapshot_is_json_safe(widget):
    import json

    snap = snapshot(
        widget, ["name", "qty", "price", "due_at", "born_on", "company", "parent", "id"]
    )
    json.dumps(snap)  # must not raise
    assert snap["price"] == "9.50"
    assert snap["due_at"] == "2026-11-30T09:00:00Z"
    assert snap["born_on"] == "2026-01-02"
    assert snap["company"] == str(widget.company_id)
    assert snap["parent"] is None and snap["id"] == str(widget.id)


def test_diff_changed_lists_only_changes():
    before = {"a": 1, "b": 2, "c": None}
    after = {"a": 1, "b": 3, "d": "x"}
    assert diff_changed(before, after) == {
        "before": {"b": 2, "d": None},  # missing and None count as the same value
        "after": {"b": 3, "d": "x"},
    }
    assert diff_changed({"a": 1}, {"a": 1}) == {"before": {}, "after": {}}


def test_check_unchanged_accepts_matching_iso_string(widget):
    stamp = widget.updated_at.isoformat().replace("+00:00", "Z")
    check_unchanged(widget, stamp)
    check_unchanged(widget, widget.updated_at)
    check_unchanged(widget, None)  # not sent: skipped


def test_check_unchanged_raises_stale_write(widget):
    old = widget.updated_at - dt.timedelta(seconds=5)  # what the client saw before the change
    with pytest.raises(StaleWrite) as caught:
        check_unchanged(widget, old.isoformat())
    assert caught.value.code == "STALE_WRITE"
    with pytest.raises(StaleWrite):
        check_unchanged(widget, "not a date")
