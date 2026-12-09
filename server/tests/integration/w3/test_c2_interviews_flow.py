"""C2 interview flow over HTTP (U28): bulk scheduling with slots and invitations, the candidate's
confirm and decline on the status page, the evening reminder, and the 48-hour nudge.

Clock: every step runs in the PAST (IST, 01-12-2026 to 03-12-2026). Interviews are scheduled for
04-12-2026, which is in the future of the frozen clock, so the reminder (tomorrow) and the nudge
(invited 48 hours earlier, still ahead) both apply. Tokens for the candidate are issued inside the
same frozen block so they never look future-dated.
"""

from __future__ import annotations

import datetime as dt

import pytest

from apps.applications.pipeline import build_full_pipeline
from apps.candidates import access
from apps.candidates.status_links import status_link_for
from apps.interviews.models import Interview
from apps.interviews.tasks import evening_reminder, unconfirmed_nudge
from apps.notifications.models import Notification
from core.models import OutboundMessage
from core.testing.asserts import assert_no_internal_fields
from tests.integration.w3.helpers import base, frozen_ist, ok

pytestmark = pytest.mark.django_db

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
SCHEDULE_DAY = "2026-12-04"
INVITE_AT = "01-12-2026 11:00"


@pytest.fixture
def shortlisted(company):
    """Three shortlisted applicants of one job."""
    first = build_full_pipeline("shortlisted", company=company)
    second = build_full_pipeline("shortlisted", company=company, job=first.job)
    third = build_full_pipeline("shortlisted", company=company, job=first.job)
    return [first, second, third]


def _bulk_body(apps, **over) -> dict:
    body = {
        "ids": [str(p.application.pk) for p in apps],
        "roundNo": 1,
        "mode": "in_person",
        "venue": "Floor 3, Tower B",
        "date": SCHEDULE_DAY,
        "firstSlot": "10:00",
        "gapMinutes": 15,
        "breakStart": "13:00",
        "breakEnd": "14:00",
    }
    body.update(over)
    return body


def _ist_clock(iso: str) -> str:
    return dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(IST).strftime("%H:%M")


def _interview_of(p) -> Interview:
    return Interview.objects.get(application_id=p.application.pk, round_no=1)


def _status_token(p) -> str:
    return status_link_for(p.application).rsplit("/status/", 1)[1]


def _trust(p, client) -> None:
    """The candidate's browser is trusted for their own email (issued inside the frozen clock)."""
    client.cookies[access.DEVICE_COOKIE] = access.issue_device(p.candidate.email_hash)


# --- scheduling and invitations ----------------------------------------------------------------------


def test_h04_bulk_schedule_spaces_the_slots_and_mails_ics_in_ist(
    api, hr_admin, company, shortlisted
):
    """H04: three shortlisted, first slot 10:00, gap 15 -> 10:00 / 10:15 / 10:30 IST; each invitation
    carries an .ics whose start reads the same clock time in IST."""
    with frozen_ist(INVITE_AT):
        preview = ok(
            api(hr_admin).post(
                f"{base(company)}/interviews/bulk-schedule/preview",
                _bulk_body(shortlisted),
                format="json",
            )
        )
        starts = [_ist_clock(row["startsAt"]) for row in preview["slots"]]
        assert starts == ["10:00", "10:15", "10:30"], preview

        ok(
            api(hr_admin).post(
                f"{base(company)}/interviews/bulk-schedule", _bulk_body(shortlisted), format="json"
            ),
            200,
        )

        for p in shortlisted:
            assert _interview_of(p).round_no == 1
        invites = list(
            OutboundMessage.objects.filter(email_type="interview_invitation").order_by("queued_at")
        )
        assert len(invites) == 3, [m.email_type for m in OutboundMessage.objects.all()]
        for mail in invites:
            assert mail.ics, "invitation carries an .ics event"
            assert _ist_clock(mail.ics["starts_at"]) in {"10:00", "10:15", "10:30"}


def test_h04_break_window_is_never_used_for_a_slot(api, hr_admin, company, shortlisted):
    """H04: no slot starts inside the break window, however the gap falls."""
    body = _bulk_body(
        shortlisted, firstSlot="10:20", gapMinutes=15, breakStart="10:25", breakEnd="10:40"
    )
    with frozen_ist(INVITE_AT):
        preview = ok(
            api(hr_admin).post(
                f"{base(company)}/interviews/bulk-schedule/preview", body, format="json"
            )
        )
    for row in preview["slots"]:
        clock = _ist_clock(row["startsAt"])
        assert not ("10:25" <= clock < "10:40"), f"slot {clock} falls in the break"


# --- candidate responses (status page) ---------------------------------------------------------------


def test_confirm_and_decline_reach_the_status_page_and_the_recruiter(
    api, hr_admin, company, shortlisted, anon_api
):
    """The candidate confirms one invitation and declines another with a reason; the recruiter gets
    a notification naming the reason; the status page carries no internal field."""
    with frozen_ist(INVITE_AT):
        ok(
            api(hr_admin).post(
                f"{base(company)}/interviews/bulk-schedule", _bulk_body(shortlisted), format="json"
            ),
            200,
        )
        confirm_p, decline_p = shortlisted[0], shortlisted[1]
        token = _status_token(confirm_p)
        _trust(confirm_p, anon_api)
        url = (
            f"/api/v1/public/applications/{token}/interviews/{_interview_of(confirm_p).pk}/confirm"
        )
        ok(anon_api.post(url, {}, format="json"))
        assert_no_internal_fields(anon_api.get(f"/api/v1/public/applications/{token}").json())

        token = _status_token(decline_p)
        _trust(decline_p, anon_api)
        url = (
            f"/api/v1/public/applications/{token}/interviews/{_interview_of(decline_p).pk}/decline"
        )
        ok(anon_api.post(url, {"reason": "Travelling that day"}, format="json"))

    assert _interview_of(confirm_p).candidate_response == "confirmed"
    assert _interview_of(decline_p).candidate_response == "declined"
    notes = Notification.objects.filter(type="interview.declined", company=company)
    assert notes.exists(), "the recruiter is notified of the decline"
    assert any("Travelling that day" in n.body for n in notes)


# --- reminders and nudge ------------------------------------------------------------------------------


def test_evening_reminder_goes_to_scheduled_once(api, hr_admin, company, shortlisted, anon_api):
    """H08: at 18:00 IST the evening before, each scheduled interview gets one reminder. A declined
    interview is not reminded. Running the task again sends nothing new (dedupe)."""
    with frozen_ist(INVITE_AT):
        ok(
            api(hr_admin).post(
                f"{base(company)}/interviews/bulk-schedule", _bulk_body(shortlisted), format="json"
            ),
            200,
        )
        declined = shortlisted[1]
        token = _status_token(declined)
        _trust(declined, anon_api)
        ok(
            anon_api.post(
                f"/api/v1/public/applications/{token}/interviews/{_interview_of(declined).pk}/decline",
                {"reason": "Away"},
                format="json",
            )
        )

    def evening_rows():
        return OutboundMessage.objects.filter(
            email_type="interview_reminder", dedupe_key__contains=":evening:"
        )

    with frozen_ist("03-12-2026 18:00"):
        before = evening_rows().count()
        evening_reminder()
        after_first = evening_rows().count()
        evening_reminder()
        after_second = evening_rows().count()

    assert after_first - before == 2, "two scheduled interviews, the declined one not reminded"
    assert after_second == after_first, "a second run sends nothing new"
    reminded = set(evening_rows().values_list("application_id", flat=True))
    assert declined.application.pk not in reminded


def test_h08_the_48_hour_nudge_goes_only_to_the_awaiting_once(
    api, hr_admin, company, shortlisted, anon_api
):
    """H08: 48 hours after the invitation, only the interview still Awaiting gets a nudge, once."""
    with frozen_ist(INVITE_AT):
        ok(
            api(hr_admin).post(
                f"{base(company)}/interviews/bulk-schedule", _bulk_body(shortlisted), format="json"
            ),
            200,
        )
        confirmed = shortlisted[0]
        token = _status_token(confirmed)
        _trust(confirmed, anon_api)
        ok(
            anon_api.post(
                f"/api/v1/public/applications/{token}/interviews/{_interview_of(confirmed).pk}/confirm",
                {},
                format="json",
            )
        )

    with frozen_ist("03-12-2026 12:00"):
        unconfirmed_nudge()
        unconfirmed_nudge()

    nudged = list(
        OutboundMessage.objects.filter(
            email_type="interview_reminder", dedupe_key__endswith=":nudge"
        )
    )
    assert len(nudged) == 2, [m.email_type for m in nudged]
    nudged_apps = [m.application_id for m in nudged]
    assert confirmed.application.pk not in nudged_apps
    assert len(set(nudged_apps)) == len(nudged_apps), "one nudge per interview"


def test_bulk_schedule_twice_is_refused_for_every_row(api, hr_admin, company, shortlisted):
    """Running the same bulk schedule twice: every row is a CONFLICT, nothing new is created."""
    with frozen_ist(INVITE_AT):
        client = api(hr_admin)
        ok(
            client.post(
                f"{base(company)}/interviews/bulk-schedule", _bulk_body(shortlisted), format="json"
            ),
            200,
        )
        count = Interview.objects.count()
        second = ok(
            client.post(
                f"{base(company)}/interviews/bulk-schedule", _bulk_body(shortlisted), format="json"
            ),
            200,
        )
    assert Interview.objects.count() == count
    assert "CONFLICT" in str(second)
