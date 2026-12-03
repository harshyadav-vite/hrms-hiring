"""H04 slot arithmetic: slot length = gap, optional break window skipped, IST without DST."""

import datetime as dt

import pytest

from apps.interviews.slots import compute_slots
from core.errors import ValidationFailed
from core.formatting import IST

DAY = dt.date(2026, 12, 14)


def hm(slots):
    return [s.astimezone(IST).strftime("%H:%M") for s in slots]


def t(text):
    return dt.time.fromisoformat(text)


def test_plain_slots_follow_the_gap():
    slots = compute_slots(date=DAY, first_slot=t("10:00"), gap_minutes=30, count=4)
    assert hm(slots) == ["10:00", "10:30", "11:00", "11:30"]


def test_slots_are_aware_ist_datetimes():
    [slot] = compute_slots(date=DAY, first_slot=t("09:15"), gap_minutes=15, count=1)
    assert slot.utcoffset() == dt.timedelta(hours=5, minutes=30)
    assert slot.astimezone(dt.UTC) == dt.datetime(2026, 12, 14, 3, 45, tzinfo=dt.UTC)


def test_break_with_15_minute_gaps_around_13_to_14():
    slots = compute_slots(
        date=DAY,
        first_slot=t("12:15"),
        gap_minutes=15,
        count=6,
        break_start=t("13:00"),
        break_end=t("14:00"),
    )
    # 12:45 ends exactly at 13:00, so it stays; 13:00 would start in the break and moves to 14:00.
    assert hm(slots) == ["12:15", "12:30", "12:45", "14:00", "14:15", "14:30"]


def test_a_slot_that_would_run_into_the_break_moves_to_its_end():
    slots = compute_slots(
        date=DAY,
        first_slot=t("12:30"),
        gap_minutes=20,
        count=4,
        break_start=t("13:00"),
        break_end=t("14:00"),
    )
    # 12:30-12:50 fits; 12:50-13:10 runs into the break so it starts at 14:00.
    assert hm(slots) == ["12:30", "14:00", "14:20", "14:40"]


def test_first_slot_inside_the_break_starts_when_it_ends():
    slots = compute_slots(
        date=DAY,
        first_slot=t("13:20"),
        gap_minutes=30,
        count=2,
        break_start=t("13:00"),
        break_end=t("14:00"),
    )
    assert hm(slots) == ["14:00", "14:30"]


def test_slots_before_and_after_the_break_are_untouched():
    slots = compute_slots(
        date=DAY,
        first_slot=t("09:00"),
        gap_minutes=60,
        count=3,
        break_start=t("13:00"),
        break_end=t("14:00"),
    )
    assert hm(slots) == ["09:00", "10:00", "11:00"]


def test_count_zero_is_empty():
    assert compute_slots(date=DAY, first_slot=t("10:00"), gap_minutes=30, count=0) == []


@pytest.mark.parametrize("gap", [0, 4, 241])
def test_gap_out_of_range_is_refused(gap):
    with pytest.raises(ValidationFailed):
        compute_slots(date=DAY, first_slot=t("10:00"), gap_minutes=gap, count=2)


def test_break_needs_both_ends_and_a_positive_length():
    with pytest.raises(ValidationFailed):
        compute_slots(
            date=DAY, first_slot=t("10:00"), gap_minutes=30, count=2, break_start=t("13:00")
        )
    with pytest.raises(ValidationFailed):
        compute_slots(
            date=DAY,
            first_slot=t("10:00"),
            gap_minutes=30,
            count=2,
            break_start=t("14:00"),
            break_end=t("13:00"),
        )


def test_slots_past_midnight_are_refused():
    with pytest.raises(ValidationFailed):
        compute_slots(date=DAY, first_slot=t("23:00"), gap_minutes=30, count=3)


def test_no_daylight_saving_shift_on_any_day():
    for day in (dt.date(2026, 3, 29), dt.date(2026, 10, 25), dt.date(2026, 11, 1)):
        slots = compute_slots(date=day, first_slot=t("10:00"), gap_minutes=30, count=2)
        assert slots[1] - slots[0] == dt.timedelta(minutes=30)
        assert {s.utcoffset() for s in slots} == {dt.timedelta(hours=5, minutes=30)}
