"""Blacklist API (U19): permissions, hashed storage, runs-twice, global entries, open applications,
bulk removal, export and no plain contact anywhere (K01-K03, AS-10)."""

from __future__ import annotations

import io
import json

import pytest
import structlog
from django.db.models import CharField, TextField
from openpyxl import load_workbook

from apps.applications.factories import ApplicationFactory
from apps.blacklist import services
from apps.blacklist.factories import BlacklistEntryFactory
from apps.blacklist.models import BlacklistEntry
from apps.blacklist.selectors import is_blocked
from apps.candidates.factories import CandidateDeviceFactory, CandidateFactory
from apps.candidates.models import CandidateDevice
from apps.forms.factories import ensure_form_version
from apps.jobs.factories import JobPostFactory
from apps.notifications.models import Notification
from core.models import Event
from core.normalize import email_hash
from core.testing.asserts import (
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
    assert_runs_twice,
)

pytestmark = pytest.mark.django_db

BASE = "/api/v1/c/vdtc/blacklist"
EMAIL_IN = "R.A.J+jobs@googlemail.com"  # normalises to raj@gmail.com (K02)
PLAIN_EMAIL = ["raj@gmail.com", "r.a.j+jobs@googlemail.com", "R.A.J+jobs@googlemail.com"]
PHONE_IN = "09876543210"  # +919876543210 (D05)
PLAIN_PHONE = ["+919876543210", "9876543210", "09876543210"]
PLAIN = PLAIN_EMAIL + PLAIN_PHONE


def add_body(**extra):
    body = {"email": EMAIL_IN, "phone": PHONE_IN, "reason": "misconduct", "note": "Abused staff"}
    body.update(extra)
    return body


def assert_no_plain(text: str) -> None:
    for plain in PLAIN:
        assert plain.lower() not in text.lower(), f"plain contact leaked: {plain[:3]}…"


@pytest.fixture
def ctx(company, hr_admin, ctx_for):
    return ctx_for(hr_admin, company)


@pytest.fixture
def job(company):
    post = JobPostFactory(company=company, state="published", slug="audit-associate")
    ensure_form_version(post)
    return post


# --- permissions and company mounting -----------------------------------------------------------


def test_permission_matrix(
    hr_admin, tech_admin, recruiter, hiring_manager, panel_user, outsider, company
):
    allowed = [hr_admin, tech_admin]
    denied = [recruiter, hiring_manager, panel_user, outsider]
    entry = BlacklistEntryFactory(added_in_company=company)
    assert_permission_matrix(BASE, "get", allowed=allowed, denied=denied)
    assert_permission_matrix(
        BASE, "post", allowed=allowed, denied=denied, data_factory=lambda u: add_body()
    )
    assert_permission_matrix(f"{BASE}/export", "get", allowed=allowed, denied=denied)
    assert_permission_matrix(
        f"{BASE}/{entry.pk}/open-applications", "get", allowed=allowed, denied=denied
    )
    assert_permission_matrix(
        f"{BASE}/bulk/remove",
        "post",
        allowed=allowed,
        denied=denied,
        data_factory=lambda u: {"ids": [], "reason": "no reason"},
    )
    assert_permission_matrix(
        f"{BASE}/{entry.pk}/remove",
        "post",
        allowed=[],
        denied=denied,
        data_factory=lambda u: {"reason": "no reason"},
    )


def test_denied_roles_change_nothing(api, recruiter, hiring_manager, panel_user, company):
    entry = BlacklistEntryFactory(added_in_company=company)
    for user in (recruiter, hiring_manager, panel_user):
        client = api(user)
        assert client.post(BASE, add_body(), format="json").status_code == 403
        resp = client.post(f"{BASE}/{entry.pk}/remove", {"reason": "try it on"}, format="json")
        assert resp.status_code == 403
    entry.refresh_from_db()
    assert entry.removed_at is None and BlacklistEntry.objects.count() == 1


def test_other_company_denied_on_this_companys_url(api, outsider, company):
    entry = BlacklistEntryFactory(added_in_company=company)
    client = api(outsider)
    assert_other_company_denied(client, "get", BASE)
    assert_other_company_denied(client, "post", BASE, add_body())
    assert_other_company_denied(client, "get", f"{BASE}/{entry.pk}/open-applications")
    assert_other_company_denied(client, "post", f"{BASE}/{entry.pk}/remove", {"reason": "try it"})
    assert_other_company_denied(client, "post", f"{BASE}/bulk/remove", {"ids": [str(entry.pk)]})
    assert_other_company_denied(client, "get", f"{BASE}/export")
    entry.refresh_from_db()
    assert entry.removed_at is None


def test_entries_are_global_a_second_company_sees_the_same_entry(
    api, hr_admin, outsider, company, other_company
):
    resp = api(hr_admin).post(BASE, add_body(), format="json")
    assert resp.status_code == 201, resp.content
    entry_id = resp.json()["id"]
    seen = api(outsider).get("/api/v1/c/vite/blacklist")
    assert seen.status_code == 200
    assert [r["id"] for r in seen.json()["results"]] == [entry_id]
    assert seen.json()["results"][0]["addedInCompany"]["name"] == company.name
    # and the other company's HR admin can end it (the entry is global; the URL only picks the roles)
    gone = api(outsider).post(
        f"/api/v1/c/vite/blacklist/{entry_id}/remove", {"reason": "Appeal accepted"}, format="json"
    )
    assert gone.status_code == 200
    assert not is_blocked(email="raj@gmail.com")


# --- add ----------------------------------------------------------------------------------------


def test_add_normalises_and_stores_only_hashes_and_masked_copies(api, hr_admin, company):
    resp = api(hr_admin).post(BASE, add_body(), format="json")
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert body["emailMasked"] == "ra****@gmail.com"
    assert body["phoneMasked"] == "+91 ••••• 43210"
    assert body["reason"] == "misconduct" and body["reasonLabel"] == "Misconduct"
    assert body["active"] is True and body["removedAt"] is None
    assert body["addedBy"]["id"] == str(hr_admin.pk)
    assert body["addedInCompany"]["id"] == str(company.pk)
    assert body["openApplications"] == 0
    assert_no_plain(json.dumps(body, ensure_ascii=False))

    entry = BlacklistEntry.objects.get()
    assert entry.email_hash == email_hash("raj@gmail.com")
    from core.normalize import phone_hash

    assert entry.phone_hash == phone_hash("+919876543210")
    for field in entry._meta.get_fields():
        if isinstance(field, (CharField, TextField)):
            assert_no_plain(str(getattr(entry, field.name) or ""))
    assert entry.created_by_id == hr_admin.pk and entry.added_by_id == hr_admin.pk


def test_gmail_variants_and_phone_variants_are_blocked(api, hr_admin):
    assert api(hr_admin).post(BASE, add_body(), format="json").status_code == 201
    for variant in ("raj@gmail.com", "r.a.j+x@googlemail.com", " RAJ@Gmail.com "):
        assert is_blocked(email=variant), variant
    for variant in ("+919876543210", "09876543210", "+91 98765 43210"):
        assert is_blocked(phone=variant), variant
    assert not is_blocked(email="raj2@gmail.com") and not is_blocked(phone="9876543211")


def test_add_with_only_a_phone_or_only_an_email(api, hr_admin):
    client = api(hr_admin)
    only_phone = client.post(BASE, add_body(email=None), format="json")
    assert only_phone.status_code == 201 and only_phone.json()["emailMasked"] == ""
    only_email = client.post(BASE, add_body(phone="", email="solo@example.test"), format="json")
    assert only_email.status_code == 201 and only_email.json()["phoneMasked"] == ""
    assert is_blocked(email="solo@example.test") and is_blocked(phone="9876543210")


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"email": None, "phone": None}, "email"),
        ({"email": "not-an-email"}, "email"),
        ({"phone": "12"}, "phone"),
        ({"reason": "rude"}, "reason"),
        ({"reason": ""}, "reason"),
        ({"note": ""}, "note"),
        ({"note": "   "}, "note"),
        ({"note": "x" * 2001}, "note"),
    ],
)
def test_validation_errors_are_per_field(api, hr_admin, changes, field):
    resp = api(hr_admin).post(BASE, add_body(**changes), format="json")
    body = assert_problem(resp, 400, "VALIDATION_ERROR")
    assert field in body["fieldErrors"]
    assert BlacklistEntry.objects.count() == 0


def test_add_runs_twice_second_is_409_already_blacklisted(api, hr_admin, ctx, company):
    client = api(hr_admin)
    first = client.post(BASE, add_body(), format="json")
    assert first.status_code == 201
    second = client.post(BASE, add_body(), format="json")
    body = assert_problem(second, 409, "CONFLICT")
    assert body["detail"] == "Already blacklisted"
    assert BlacklistEntry.objects.count() == 1
    refused = list(Event.objects.filter(event_type="blacklist.entry.add_refused"))
    assert len(refused) == 1
    assert_no_plain(json.dumps(refused[0].payload, ensure_ascii=False))
    assert refused[0].payload["email_masked"] == "ra****@gmail.com"
    # same through the service (the import and the drawer use it)
    assert_runs_twice(
        lambda: services.add_entry(ctx, email="other@example.test", reason="other", note="x note"),
        code="CONFLICT",
        model=BlacklistEntry,
    )


def test_race_on_the_phone_reports_the_error_under_phone(ctx, monkeypatch):
    """Two people add the same phone at once: the loser's 409 names the phone, not the email."""
    BlacklistEntryFactory(email=None, phone="+919876543210")
    real = services._active_matches
    calls = {"n": 0}

    def blind_first(ident):  # the pre-check sees nothing, as it would just before the other insert
        calls["n"] += 1
        return [] if calls["n"] == 1 else real(ident)

    monkeypatch.setattr(services, "_active_matches", blind_first)
    with pytest.raises(services.AlreadyBlacklisted) as raised:
        services.add_entry(
            ctx, email="new.person@example.test", phone="9876543210", reason="other", note="Dup"
        )
    assert list(raised.value.field_errors) == ["phone"]
    assert Event.objects.filter(event_type="blacklist.entry.add_refused").count() == 1


def test_one_contact_already_blocked_refuses_the_whole_entry(api, hr_admin):
    BlacklistEntryFactory(email="raj@gmail.com", phone=None)
    resp = api(hr_admin).post(BASE, add_body(), format="json")
    body = assert_problem(resp, 409, "CONFLICT")
    assert "email" in body["fieldErrors"] and "phone" not in body["fieldErrors"]
    assert not is_blocked(phone="9876543210")


def test_same_request_key_replays_and_creates_one_entry(api, hr_admin):
    client = api(hr_admin)
    headers = {"HTTP_IDEMPOTENCY_KEY": "u19-add-once-0001"}
    first = client.post(BASE, add_body(), format="json", **headers)
    again = client.post(BASE, add_body(), format="json", **headers)
    assert first.status_code == again.status_code == 201
    assert first.json()["id"] == again.json()["id"]
    assert BlacklistEntry.objects.count() == 1


def test_add_event_has_masked_values_and_no_plain_anywhere(api, hr_admin, company):
    with structlog.testing.capture_logs() as logs:
        resp = api(hr_admin).post(BASE, add_body(), format="json")
    assert resp.status_code == 201
    events = list(Event.objects.filter(event_type="blacklist.entry.added"))
    assert len(events) == 1 and events[0].company_id == company.pk
    assert (
        events[0].subject_id == resp.json()["id"] or str(events[0].subject_id) == resp.json()["id"]
    )
    assert events[0].payload["reason"] == "misconduct"
    assert_no_plain(json.dumps(events[0].payload, ensure_ascii=False))
    assert_no_plain(json.dumps(logs, default=str, ensure_ascii=False))
    for event in Event.objects.all():
        assert_no_plain(json.dumps(event.payload, default=str, ensure_ascii=False))


def test_adding_ends_trusted_devices_of_the_blocked_email(api, hr_admin):
    keep = CandidateDeviceFactory()
    gone = CandidateDeviceFactory(email_hash=email_hash("raj@gmail.com"))
    assert api(hr_admin).post(BASE, add_body(), format="json").status_code == 201
    assert not CandidateDevice.objects.filter(pk=gone.pk).exists()
    assert CandidateDevice.objects.filter(pk=keep.pk).exists()


# --- remove -------------------------------------------------------------------------------------


def test_remove_needs_a_reason_and_is_terminal(api, hr_admin, ctx):
    entry_id = api(hr_admin).post(BASE, add_body(), format="json").json()["id"]
    url = f"{BASE}/{entry_id}/remove"
    client = api(hr_admin)
    assert_problem(client.post(url, {}, format="json"), 400, "VALIDATION_ERROR")
    assert_problem(client.post(url, {"reason": " a "}, format="json"), 400, "VALIDATION_ERROR")
    assert is_blocked(email="raj@gmail.com")

    done = client.post(url, {"reason": "Added by mistake"}, format="json")
    assert done.status_code == 200
    body = done.json()
    assert body["active"] is False and body["removeReason"] == "Added by mistake"
    assert body["removedBy"]["id"] == str(hr_admin.pk) and body["removedAt"]
    assert not is_blocked(email="raj@gmail.com") and not is_blocked(phone="9876543210")

    again = client.post(url, {"reason": "Added by mistake"}, format="json")
    assert assert_problem(again, 409, "STATE_NOT_ALLOWED")
    entry = BlacklistEntry.objects.get()
    assert entry.remove_reason == "Added by mistake"  # the second run changed nothing
    assert Event.objects.filter(event_type="blacklist.entry.removed").count() == 1
    assert Event.objects.filter(event_type="blacklist.entry.remove_refused").count() == 1
    removed = Event.objects.get(event_type="blacklist.entry.removed")
    assert_no_plain(json.dumps(removed.payload, ensure_ascii=False))


def test_service_remove_runs_twice(ctx):
    entry = BlacklistEntryFactory(added_in_company=ctx.company)
    assert_runs_twice(
        lambda: services.remove_entry(ctx, entry.pk, "Appeal accepted"),
        code="STATE_NOT_ALLOWED",
        model=BlacklistEntry,
    )


def test_unknown_entry_is_404(api, hr_admin):
    url = f"{BASE}/019b0000-0000-7000-8000-000000000000"
    assert_problem(
        api(hr_admin).post(f"{url}/remove", {"reason": "no such"}, format="json"), 404, "NOT_FOUND"
    )
    assert_problem(api(hr_admin).get(f"{url}/open-applications"), 404, "NOT_FOUND")


def test_re_adding_after_removal_creates_a_new_entry_and_keeps_history(api, hr_admin):
    client = api(hr_admin)
    first = client.post(BASE, add_body(), format="json").json()["id"]
    client.post(f"{BASE}/{first}/remove", {"reason": "Appeal accepted"}, format="json")
    second = client.post(BASE, add_body(note="Did it again"), format="json")
    assert second.status_code == 201 and second.json()["id"] != first
    rows = BlacklistEntry.objects.order_by("created_at")
    assert rows.count() == 2
    assert rows[0].removed_at is not None and rows[0].remove_reason == "Appeal accepted"
    assert rows[1].removed_at is None and rows[1].note == "Did it again"
    assert is_blocked(email="raj@gmail.com")
    listing = client.get(BASE).json()
    assert {r["id"]: r["active"] for r in listing["results"]} == {
        first: False,
        second.json()["id"]: True,
    }


# --- list ---------------------------------------------------------------------------------------


def test_list_filters_search_and_sort(api, hr_admin, ctx, company, other_company):
    a = BlacklistEntryFactory(
        email="alpha@example.test",
        phone=None,
        reason="misconduct",
        added_in_company=company,
        note="Shouted at the panel",
    )
    b = BlacklistEntryFactory(
        email=None,
        phone="+919876500001",
        reason="no_show_twice",
        added_in_company=other_company,
        note="Missed two interviews",
    )
    c = BlacklistEntryFactory(
        email="gamma@example.test", phone=None, reason="other", added_in_company=company
    )
    services.remove_entry(ctx, c.pk, "Appeal accepted")
    client = api(hr_admin)

    def ids(query=""):
        resp = client.get(f"{BASE}?{query}")
        assert resp.status_code == 200, resp.content
        return {r["id"] for r in resp.json()["results"]}

    assert ids() == {str(a.pk), str(b.pk), str(c.pk)}
    assert ids("active=true") == {str(a.pk), str(b.pk)}
    assert ids("active=false") == {str(c.pk)}
    assert ids("reason=no_show_twice") == {str(b.pk)}
    assert ids("reason=misconduct,other") == {str(a.pk), str(c.pk)}
    assert ids(f"addedInCompany={other_company.pk}") == {str(b.pk)}
    assert ids(f"addedInCompany={other_company.slug}") == {str(b.pk)}
    assert ids(f"id={a.pk}") == {str(a.pk)}
    assert ids("search=al****") == {str(a.pk)}
    assert ids("search=interviews") == {str(b.pk)}
    assert ids("addedAt_from=2020-01-01&addedAt_to=2099-01-01") == {str(a.pk), str(b.pk), str(c.pk)}
    assert ids("addedAt_to=2020-01-01") == set()
    assert_problem(client.get(f"{BASE}?reason=rude"), 400, "VALIDATION_ERROR")
    assert_problem(client.get(f"{BASE}?active=maybe"), 400, "VALIDATION_ERROR")
    assert client.get(f"{BASE}?sort=-addedAt").status_code == 200
    assert client.get(f"{BASE}?sort=emailHash").status_code == 400  # hashes are not sortable


def test_list_payload_never_carries_hashes(api, hr_admin):
    BlacklistEntryFactory(email="hash.check@example.test", phone="+919876500002")
    text = api(hr_admin).get(BASE).content.decode()
    assert "hash" not in text.lower()
    assert email_hash("hash.check@example.test") not in text
    assert "hash.check@example.test" not in text


# --- open applications: nothing automatic -------------------------------------------------------


@pytest.fixture
def world(company, other_company, full_pipeline):
    """A candidate with an open application in each company, one rejected, and an unrelated one."""
    mine = full_pipeline("applied", company=company)
    theirs = full_pipeline("applied", company=other_company)
    person = CandidateFactory(email="raj@gmail.com", phone="+919876543210", full_name="Raj Kumar")
    open_here = ApplicationFactory(job_post=mine.job, candidate=person, stage="screening")
    closed_here = ApplicationFactory(
        job_post=full_pipeline("applied", company=company).job, candidate=person, stage="rejected"
    )
    open_there = ApplicationFactory(job_post=theirs.job, candidate=person, stage="applied")
    unrelated = ApplicationFactory(job_post=mine.job)
    return type("W", (), {
        "mine": mine, "theirs": theirs, "person": person, "open_here": open_here,
        "closed_here": closed_here, "open_there": open_there, "unrelated": unrelated,
    })()  # fmt: skip


def test_add_lists_open_applications_notifies_and_changes_nothing(
    api, world, company, other_company
):
    before = {a.pk: (a.stage, a.is_open) for a in (world.open_here, world.open_there)}
    resp = api(world.mine.hr).post(BASE, add_body(), format="json")
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert body["openApplications"] == 1 and body["otherCompanyOpenApplications"] == 1

    for application in (world.open_here, world.open_there):  # plan "Effect": nothing automatic
        application.refresh_from_db()
        assert (application.stage, application.is_open) == before[application.pk]
    assert Event.objects.filter(event_type="applications.application.stage_changed").count() == 0

    mine = Notification.objects.filter(
        user=world.mine.hr, type="blacklist.open_applications", company=company
    )
    theirs = Notification.objects.filter(
        user=world.theirs.hr, type="blacklist.open_applications", company=other_company
    )
    assert mine.count() == 1 and theirs.count() == 1
    note = mine.get()
    assert note.link == f"/c/vdtc/blacklist?entry={body['id']}"
    assert "1 open application " in note.title + " "
    assert_no_plain(note.title + note.body)
    assert theirs.get().link == f"/c/vite/blacklist?entry={body['id']}"


def test_no_notification_when_nobody_has_open_applications(api, hr_admin):
    api(hr_admin).post(BASE, add_body(email="nobody@example.test", phone=None), format="json")
    assert Notification.objects.filter(type="blacklist.open_applications").count() == 0


def test_open_applications_list_current_company_rows_and_other_company_count(api, world):
    entry_id = api(world.mine.hr).post(BASE, add_body(), format="json").json()["id"]
    resp = api(world.mine.hr).get(f"{BASE}/{entry_id}/open-applications")
    assert resp.status_code == 200
    data = resp.json()
    assert data["otherCompanyCount"] == 1
    assert len(data["results"]) == 1
    row = data["results"][0]
    assert row["applicationId"] == str(world.open_here.pk)
    assert row["number"] == world.open_here.number
    assert row["jobTitle"] == world.mine.job.title
    assert row["stageLabel"] == "Screening" and row["companySlug"] == "vdtc"
    assert row["submittedAt"]
    assert str(world.open_there.pk) not in json.dumps(data)  # other company: a number only
    assert str(world.closed_here.pk) not in json.dumps(data)  # not open
    assert str(world.unrelated.pk) not in json.dumps(data)
    assert_no_plain(json.dumps(data, ensure_ascii=False))


def test_other_company_hr_sees_their_own_open_applications_for_a_global_entry(api, world):
    entry_id = api(world.mine.hr).post(BASE, add_body(), format="json").json()["id"]
    resp = api(world.theirs.hr).get(f"/api/v1/c/vite/blacklist/{entry_id}/open-applications")
    assert resp.status_code == 200
    data = resp.json()
    assert [r["applicationId"] for r in data["results"]] == [str(world.open_there.pk)]
    assert data["otherCompanyCount"] == 1  # the other side's number, never its rows


def test_open_applications_match_by_phone_alone_and_removed_entry_has_none(api, world):
    client = api(world.mine.hr)
    entry_id = client.post(BASE, add_body(email=None), format="json").json()["id"]
    assert len(client.get(f"{BASE}/{entry_id}/open-applications").json()["results"]) == 1
    client.post(f"{BASE}/{entry_id}/remove", {"reason": "Appeal accepted"}, format="json")
    data = client.get(f"{BASE}/{entry_id}/open-applications").json()
    assert data == {"results": [], "otherCompanyCount": 0}


# --- drawer action: add from an application ----------------------------------------------------


def test_application_id_filter_matches_the_candidates_hashes(api, world):
    client = api(world.mine.hr)
    entry = BlacklistEntryFactory(
        email=None, phone="+919876543210", added_in_company=world.mine.company
    )
    BlacklistEntryFactory(email="someone.else@example.test", phone=None)
    resp = client.get(f"{BASE}?applicationId={world.open_here.pk}&active=true")
    assert resp.status_code == 200
    assert [r["id"] for r in resp.json()["results"]] == [str(entry.pk)]
    # matched by the phone only: the email is not covered (the drawer relies on this)
    assert resp.json()["results"][0]["matchedBy"] == {"email": False, "phone": True}
    both = BlacklistEntryFactory(
        email="raj@gmail.com", phone=None, added_in_company=world.mine.company
    )
    seen = client.get(f"{BASE}?applicationId={world.open_here.pk}&active=true").json()["results"]
    assert {r["id"]: r["matchedBy"] for r in seen}[str(both.pk)] == {"email": True, "phone": False}
    clean = client.get(f"{BASE}?applicationId={world.unrelated.pk}&active=true")
    assert clean.json()["results"] == []


def test_add_from_application_uses_the_candidates_hashes_and_never_returns_plain(api, world):
    client = api(world.mine.hr)
    resp = client.post(
        BASE,
        {
            "applicationId": str(world.open_here.pk),
            "reason": "fraudulent_documents",
            "note": "Fake PAN",
        },
        format="json",
    )
    assert resp.status_code == 201, resp.content
    entry = BlacklistEntry.objects.get()
    assert (
        entry.email_hash == world.person.email_hash and entry.phone_hash == world.person.phone_hash
    )
    assert entry.email_masked == "ra****@gmail.com" and entry.phone_masked == "+91 ••••• 43210"
    assert_no_plain(resp.content.decode())
    assert entry.added_in_company_id == world.mine.company.pk
    # second run: both contacts are blocked now
    again = client.post(
        BASE,
        {"applicationId": str(world.open_here.pk), "reason": "other", "note": "Again"},
        format="json",
    )
    assert assert_problem(again, 409, "CONFLICT")["detail"] == "Already blacklisted"
    assert BlacklistEntry.objects.count() == 1


def test_add_from_application_skips_the_contact_that_is_already_blocked(api, world):
    BlacklistEntryFactory(email="raj@gmail.com", phone=None)
    resp = api(world.mine.hr).post(
        BASE,
        {"applicationId": str(world.open_here.pk), "reason": "misconduct", "note": "Rude"},
        format="json",
    )
    assert resp.status_code == 201
    new = BlacklistEntry.objects.get(pk=resp.json()["id"])
    assert new.email_hash is None and new.phone_hash == world.person.phone_hash


def test_add_from_application_of_another_company_is_404(api, world, hr_admin):
    resp = api(hr_admin).post(
        BASE,
        {"applicationId": str(world.open_there.pk), "reason": "misconduct", "note": "Rude"},
        format="json",
    )
    assert_problem(resp, 404, "NOT_FOUND")
    assert BlacklistEntry.objects.count() == 0
    assert_problem(
        api(hr_admin).get(f"{BASE}?applicationId={world.open_there.pk}"), 404, "NOT_FOUND"
    )


# --- bulk remove --------------------------------------------------------------------------------


def test_bulk_remove_runs_twice(api, hr_admin, company):
    a, b = (BlacklistEntryFactory(added_in_company=company) for _ in range(2))
    payload = {"ids": [str(a.pk), str(b.pk), "not-an-id"], "reason": "Cleared after review"}
    client = api(hr_admin)
    first = client.post(f"{BASE}/bulk/remove", payload, format="json")
    assert first.status_code == 200, first.content
    data = first.json()
    assert data["succeeded"] == 2 and data["failed"] == 1
    assert [r["code"] for r in data["results"] if not r["ok"]] == ["VALIDATION_ERROR"]
    second = client.post(f"{BASE}/bulk/remove", payload, format="json").json()
    assert second["succeeded"] == 0
    codes = {r["id"]: r.get("code") for r in second["results"]}
    assert codes[str(a.pk)] == codes[str(b.pk)] == "STATE_NOT_ALLOWED"
    a.refresh_from_db()
    assert a.removed_at is not None and a.remove_reason == "Cleared after review"
    assert Event.objects.filter(event_type="blacklist.entry.removed").count() == 2
    assert Event.objects.filter(event_type="blacklist.entry.bulk_removed").count() == 2


def test_bulk_remove_needs_a_reason_and_by_filter(api, hr_admin, company):
    a = BlacklistEntryFactory(added_in_company=company, reason="no_show_twice")
    BlacklistEntryFactory(added_in_company=company, reason="other")
    client = api(hr_admin)
    assert_problem(
        client.post(f"{BASE}/bulk/remove", {"ids": [str(a.pk)]}, format="json"),
        400,
        "VALIDATION_ERROR",
    )
    resp = client.post(
        f"{BASE}/bulk/remove",
        {"filter": {"reason": "no_show_twice", "active": "true"}, "reason": "Policy changed"},
        format="json",
    )
    assert resp.status_code == 200 and resp.json()["succeeded"] == 1
    assert BlacklistEntry.objects.filter(removed_at__isnull=True).count() == 1


# --- export: masked only ------------------------------------------------------------------------


def test_export_is_masked_xlsx_and_csv(api, hr_admin, company):
    api(hr_admin).post(BASE, add_body(note='=HYPERLINK("http://x")'), format="json")
    client = api(hr_admin)
    resp = client.get(f"{BASE}/export?format=xlsx")
    assert resp.status_code == 200, resp.content
    assert "Blacklist_VDTC_" in resp["Content-Disposition"]
    sheet = load_workbook(io.BytesIO(resp.content)).active
    cells = [str(c.value) for row in sheet.iter_rows() for c in row if c.value is not None]
    text = "\n".join(cells)
    assert "ra****@gmail.com" in text and "+91 ••••• 43210" in text and "Misconduct" in text
    assert_no_plain(text)
    assert any(c.startswith("'=HYPERLINK") for c in cells)  # formula text is defused (D10)
    csv_resp = client.get(f"{BASE}/export?format=csv&active=true")
    assert csv_resp.status_code == 200
    assert_no_plain(csv_resp.content.decode("utf-8-sig"))
    assert Event.objects.filter(event_type="export.downloaded").count() == 2
    for event in Event.objects.filter(event_type="export.downloaded"):
        assert_no_plain(json.dumps(event.payload, default=str, ensure_ascii=False))


# --- the OTP refusal stays neutral (U15 owns it) -----------------------------------------------


def test_otp_send_for_a_blocked_email_is_the_neutral_refusal(
    api, hr_admin, anon_api, job, mail_outbox
):
    assert api(hr_admin).post(BASE, add_body(), format="json").status_code == 201
    resp = anon_api.post(
        "/api/v1/public/otp/send",
        {"purpose": "apply", "email": "raj@gmail.com", "jobId": str(job.id)},
        format="json",
    )
    body = assert_problem(resp, 403, "APPLICATION_REFUSED")
    assert body["detail"] == "We are unable to accept an application from this email address."
    assert (
        "blacklist" not in json.dumps(body).lower() and "misconduct" not in json.dumps(body).lower()
    )
    assert len(mail_outbox) == 0
    # once removed the same address gets a code again
    entry_id = BlacklistEntry.objects.get().pk
    assert (
        api(hr_admin)
        .post(f"{BASE}/{entry_id}/remove", {"reason": "Appeal accepted"}, format="json")
        .status_code
        == 200
    )
    again = anon_api.post(
        "/api/v1/public/otp/send",
        {"purpose": "apply", "email": "raj@gmail.com", "jobId": str(job.id)},
        format="json",
    )
    assert again.status_code == 200
