"""A lone CR or other control character must not start a new iCalendar content line."""

from __future__ import annotations

import datetime as dt

from core.messaging.ics import IcsEvent, build_ics

EVIL = "Hello\rATTENDEE:mailto:evil@example.test\x00\x1b\u2028X-INJECT:1\tend"


def _event(**kw) -> IcsEvent:
    base = dict(
        uid="int-1@hrms",
        starts_at=dt.datetime(2026, 12, 1, 9, 0, tzinfo=dt.UTC),
        ends_at=dt.datetime(2026, 12, 1, 9, 45, tzinfo=dt.UTC),
        summary="Interview",
        location="Office",
        description="Bring ID",
    )
    base.update(kw)
    return IcsEvent(**base)


def test_a_lone_cr_or_control_character_cannot_inject_a_property():
    text = build_ics(
        _event(summary=EVIL, description=EVIL, location=EVIL), organizer_email="hr@vdtc.co.in"
    ).decode()
    lines = text.split("\r\n")
    assert not any(line.startswith(("ATTENDEE", "X-INJECT")) for line in lines)
    assert "\x00" not in text and "\x1b" not in text and "\u2028" not in text
    assert text.count("\r") == text.count("\r\n")  # every CR belongs to a CRLF
    assert "Hello\\nATTENDEE:mailto:evil@example.test" in text  # kept as plain text
    assert "X-INJECT:1 end" in text  # the tab became a space


def test_normal_text_is_unchanged():
    text = build_ics(
        _event(summary="Round 1, Office; 2nd floor", description="a\nb"),
        organizer_email="hr@vdtc.co.in",
    ).decode()
    assert "SUMMARY:Round 1\\, Office\\; 2nd floor" in text
    assert "DESCRIPTION:a\\nb" in text
