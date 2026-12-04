"""Review fixes of U16 (C6): contact-view audit, unmask throttle, history registry entry."""

import datetime as dt

import pytest
import time_machine

from apps.applications.services import access
from apps.applications.tests.conftest import BASE
from core import registries
from core.events import record_event
from core.models import Event
from core.testing.asserts import assert_masked_email, assert_problem

pytestmark = pytest.mark.django_db


def contact_events():
    return Event.objects.filter(event_type="pii.contact_viewed")


# --- M1 contact-view audit --------------------------------------------------------------------


def test_reopening_the_same_applicant_is_one_contact_view(w, api):
    client = api(w.hr)
    for _ in range(3):  # focus refetches, J then K and back again
        assert client.get(f"{BASE}/applications/{w.a1.pk}").status_code == 200
    assert contact_events().filter(subject_id=w.a1.pk).count() == 1
    client.get(f"{BASE}/applications/{w.a2.pk}")
    assert contact_events().count() == 2  # another applicant is another opening


def test_another_person_opening_the_same_applicant_is_logged_too(w, api):
    api(w.hr).get(f"{BASE}/applications/{w.a1.pk}")
    api(w.hr2).get(f"{BASE}/applications/{w.a1.pk}")
    assert contact_events().filter(subject_id=w.a1.pk).count() == 2


def test_an_opening_after_the_window_is_logged_again(w, api, monkeypatch):
    client = api(w.hr)
    client.get(f"{BASE}/applications/{w.a1.pk}")
    monkeypatch.setattr(access, "CONTACT_VIEW_WINDOW", dt.timedelta(seconds=-1))
    client.get(f"{BASE}/applications/{w.a1.pk}")
    assert contact_events().filter(subject_id=w.a1.pk).count() == 2


def test_action_responses_carry_masked_contact_and_log_no_view(w, api):
    client = api(w.hr)
    moved = client.post(
        f"{BASE}/applications/{w.a1.pk}/move", {"toStage": "screening"}, format="json"
    ).json()
    assert moved["contactMasked"] is True
    assert_masked_email(moved["email"])
    assert w.a1.candidate.email not in str(moved)
    rejected = client.post(
        f"{BASE}/applications/{w.a2.pk}/reject",
        {"rejectionReasonId": str(w.reason.pk)},
        format="json",
    ).json()
    assert rejected["contactMasked"] is True
    assert contact_events().count() == 0


def test_a_list_page_with_unmasked_contact_logs_one_event_not_one_per_row(w, api):
    client = api(w.hr)
    rows = client.get(f"{BASE}/applications").json()["results"]
    assert len(rows) == 6 and all(r["contactMasked"] is False for r in rows)
    [event] = contact_events()
    assert event.payload["screen"] == "Applicants" and event.payload["row_count"] == 6
    api(w.rec).get(f"{BASE}/applications")
    assert contact_events().count() == 1  # a masked page logs nothing


def test_the_board_logs_one_event_only_when_it_shows_unmasked_contact(w, api):
    api(w.rec).get(f"{BASE}/applications/board/{w.jp.pk}")
    assert contact_events().count() == 0
    api(w.hr).get(f"{BASE}/applications/board/{w.jp.pk}")
    [event] = contact_events()
    assert event.payload["screen"] == "Board"


# --- M2 unmask throttle -----------------------------------------------------------------------


def test_unmask_is_throttled_per_user(w, api):
    url = f"{BASE}/applications/{w.a1.pk}/unmask-compensation"
    # the limiter uses fixed one-minute windows: keep all calls inside one window (past moment);
    # sign in inside the frozen clock so the tokens are valid at that moment
    with time_machine.travel(dt.datetime(2026, 12, 1, 10, 0, 5, tzinfo=dt.UTC), tick=False):
        client = api(w.hr)
        for _ in range(10):
            ok = client.post(url, {"reason": "Offer budget check"}, format="json")
            assert ok.status_code == 200
        assert_problem(
            client.post(url, {"reason": "Offer budget check"}, format="json"), 429, "RATE_LIMITED"
        )
        # another HR admin has their own allowance
        other = api(w.hr2).post(url, {"reason": "Offer budget check"}, format="json")
        assert other.status_code == 200
    assert Event.objects.filter(event_type="pii.compensation_unmasked").count() == 11


# --- L1 history registry entry ----------------------------------------------------------------


def test_history_gate_and_filter_come_from_the_registry_entry(w, api):
    entry = registries.history_subjects.get("application")
    assert callable(entry) and hasattr(entry, "filter") and hasattr(entry, "can_view")
    # a panel seat passes the gate, but the applicant is not theirs: 404
    assert_problem(api(w.panel_user).get(f"{BASE}/history/application/{w.a1.pk}"), 404, "NOT_FOUND")
    assert_problem(api(w.nobody).get(f"{BASE}/history/application/{w.a1.pk}"), 403, "FORBIDDEN")
    assert api(w.panel_user).get(f"{BASE}/history/application/{w.ap_live.pk}").status_code == 200


def test_another_units_plain_callable_entry_still_works_without_the_application_gate(w, api):
    seen = []

    def gate(ctx, subject_id):
        seen.append(subject_id)
        return True

    record_event(
        event_type="pii.contact_viewed",
        company=w.company,
        subject_type="thing",
        subject_id=w.a1.pk,
        payload={},
    )
    registries.history_subjects.register("thing", gate)
    try:
        # a user with no application key at all may still be allowed by that unit's own gate
        resp = api(w.nobody).get(f"{BASE}/history/thing/{w.a1.pk}")
    finally:
        registries.history_subjects._items.pop("thing", None)
    assert resp.status_code == 200 and seen == [w.a1.pk]
    assert [i["eventType"] for i in resp.json()["results"]] == ["pii.contact_viewed"]  # unfiltered
