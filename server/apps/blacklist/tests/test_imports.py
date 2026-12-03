"""Excel import of blacklist entries (U19): inserts only, duplicates skipped, runs twice, and the
import batch keeps no plain email or phone (``ImportSpec.redact_row``)."""

from __future__ import annotations

import io
import json

import pytest
from openpyxl import load_workbook

from apps.blacklist.factories import BlacklistEntryFactory
from apps.blacklist.models import BlacklistEntry
from apps.blacklist.selectors import is_blocked
from apps.candidates.factories import CandidateDeviceFactory
from apps.candidates.models import CandidateDevice
from core.models import Event, ImportBatch
from core.normalize import email_hash
from core.testing.asserts import assert_other_company_denied, assert_permission_matrix

pytestmark = pytest.mark.django_db
BASE = "/api/v1/c/vdtc/imports/blacklist"


def run_import(client, rows, filename="blacklist.xlsx"):
    resp = client.post(f"{BASE}/validate", {"filename": filename, "rows": rows}, format="json")
    assert resp.status_code == 200, resp.content
    batch = resp.json()
    indexes = [r["index"] for r in batch["rows"] if r["status"] != "invalid"]
    done = client.post(
        f"{BASE}/commit", {"batchId": batch["batchId"], "rowIndexes": indexes}, format="json"
    )
    assert done.status_code == 200, done.content
    return batch, done.json()


def row(email="", phone="", reason="Misconduct", note="Abused staff"):
    return {"email": email, "phone": phone, "reason": reason, "note": note}


def test_schema_and_template(api, hr_admin):
    client = api(hr_admin)
    schema = client.get(f"{BASE}/schema").json()
    assert [c["key"] for c in schema["columns"]] == ["email", "phone", "reason", "note"]
    reason = next(c for c in schema["columns"] if c["key"] == "reason")
    assert reason["required"] and "Misconduct" in reason["choices"]
    template = client.get(f"{BASE}/template")
    assert template.status_code == 200
    sheet = load_workbook(io.BytesIO(template.content))["Import"]
    assert [c.value for c in sheet[1]] == ["Email", "Phone", "Reason", "Note"]


def test_import_permissions(
    api, hr_admin, tech_admin, recruiter, hiring_manager, panel_user, outsider
):
    assert_permission_matrix(
        f"{BASE}/validate",
        "post",
        allowed=[hr_admin, tech_admin],
        denied=[recruiter, hiring_manager, panel_user, outsider],
        data_factory=lambda u: {"filename": "x.xlsx", "rows": [row("a@example.test")]},
    )
    assert_other_company_denied(
        api(outsider),
        "post",
        f"{BASE}/commit",
        {"batchId": "019b0000-0000-7000-8000-000000000000", "rowIndexes": [0]},
    )


def test_import_inserts_normalises_and_skips_duplicates(api, hr_admin, company):
    BlacklistEntryFactory(email="already@example.test", phone=None, added_in_company=company)
    BlacklistEntryFactory(email=None, phone="+919876500001", added_in_company=company)
    CandidateDeviceFactory(email_hash=email_hash("raj@gmail.com"))
    rows = [
        row("R.A.J+jobs@googlemail.com", "09876543210"),  # new
        row("raj@gmail.com"),  # same person as row 1 (K02): duplicate in the file? different pair
        row("Already@Example.test"),  # active in the database
        row("", "98765 00001", "No-show twice"),  # phone active in the database
        row("fresh@example.test", "", "Fraudulent documents"),  # new
        row("", "", "Misconduct"),  # nothing to match
        row("bad", "", "Misconduct"),  # not an email
        row("x@example.test", "", "Rude"),  # unknown reason
        row("y@example.test", "", "Other", ""),  # note missing
    ]
    batch, result = run_import(api(hr_admin), rows)
    statuses = [r["status"] for r in batch["rows"]]
    assert statuses == [
        "valid", "valid", "duplicate", "duplicate", "valid", "valid", "invalid", "invalid", "invalid"
    ]  # fmt: skip
    # row 2 is the same email as row 1 but with no phone, so only the commit sees the clash;
    # row 6 has no contact and fails at commit with a message
    assert result["created"] == 2 and result["failed"] == 1 and result["skippedDuplicate"] == 3
    by_index = {r["index"]: r for r in result["rows"]}
    assert by_index[1]["status"] == "skipped_duplicate"
    assert by_index[5]["status"] == "failed" and by_index[5]["errors"]
    assert BlacklistEntry.objects.filter(removed_at__isnull=True).count() == 4
    assert is_blocked(email="raj@gmail.com") and is_blocked(phone="9876543210")
    assert is_blocked(email="fresh@example.test")
    assert not CandidateDevice.objects.filter(email_hash=email_hash("raj@gmail.com")).exists()
    entry = BlacklistEntry.objects.get(email_hash=email_hash("raj@gmail.com"))
    assert entry.reason == "misconduct" and entry.email_masked == "ra****@gmail.com"
    assert entry.added_by_id == hr_admin.pk
    # row 1 is refused at commit (same email as row 0): that refusal is an event, kept even though
    # the row's savepoint rolled back; rows skipped at validate never reach the service
    refused = Event.objects.filter(event_type="blacklist.entry.add_refused", source="import")
    assert refused.count() == 1
    assert refused[0].payload["email_masked"] == "ra****@gmail.com"
    created = Event.objects.filter(event_type="blacklist.entry.added", source="import")
    assert created.count() == 2
    assert all(e.payload["import_batch_id"] == batch["batchId"] for e in created)


def test_importing_the_same_file_twice_creates_nothing_new(api, hr_admin):
    client = api(hr_admin)
    rows = [row("one@example.test"), row("", "9876500010", "Other"), row("two@example.test")]
    _, first = run_import(client, rows)
    assert first["created"] == 3
    entries = BlacklistEntry.objects.count()
    events = Event.objects.filter(event_type="blacklist.entry.added").count()
    _, second = run_import(client, rows)
    assert second["created"] == 0 and second["failed"] == 0
    # a new file name with the same rows is a new run of the same rows: every one is skipped
    _, third = run_import(client, rows + [row("three@example.test")], "other.xlsx")
    assert third["created"] == 1 and third["skippedDuplicate"] == 3
    assert BlacklistEntry.objects.count() == entries + 1
    assert Event.objects.filter(event_type="blacklist.entry.added").count() == events + 1


def test_commit_twice_runs_twice(api, hr_admin):
    client = api(hr_admin)
    batch = client.post(
        f"{BASE}/validate",
        {"filename": "t.xlsx", "rows": [row("once@example.test")]},
        format="json",
    ).json()
    payload = {"batchId": batch["batchId"], "rowIndexes": [0]}
    first = client.post(f"{BASE}/commit", payload, format="json").json()
    second = client.post(f"{BASE}/commit", payload, format="json").json()
    assert first["created"] == 1 and second["created"] == 0
    assert BlacklistEntry.objects.filter(email_hash=email_hash("once@example.test")).count() == 1


def test_a_removed_entry_can_be_imported_again(api, hr_admin, ctx_for, company):
    from apps.blacklist import services

    client = api(hr_admin)
    _, first = run_import(client, [row("back@example.test")])
    entry = BlacklistEntry.objects.get()
    services.remove_entry(ctx_for(hr_admin, company), entry.pk, "Appeal accepted")
    _, second = run_import(client, [row("back@example.test", note="Again")], "again.xlsx")
    assert first["created"] == 1 and second["created"] == 1
    assert BlacklistEntry.objects.count() == 2


def test_the_batch_events_and_responses_hold_no_plain_contact(api, hr_admin):
    client = api(hr_admin)
    rows = [row("Plain.Person@example.test", "+919812345678"), row("bad email", "")]
    batch, result = run_import(client, rows)
    stored = ImportBatch.objects.get(pk=batch["batchId"])
    text = json.dumps(
        [stored.rows, stored.checksum, batch, result], default=str, ensure_ascii=False
    )
    for plain in ("plain.person@example.test", "919812345678", "9812345678", "bad email"):
        assert plain not in text.lower(), plain
    assert "pl****@example.test" in text and "+91 ••••• 45678" in text
    for event in Event.objects.all():
        payload = json.dumps(event.payload, default=str, ensure_ascii=False).lower()
        assert "plain.person@example.test" not in payload and "9812345678" not in payload
