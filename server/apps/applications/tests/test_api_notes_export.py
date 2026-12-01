"""Notes, tags, history, resume access and export (U16 C3)."""

import io
import json

import pytest
from django.db import connection
from openpyxl import load_workbook

from apps.applications.factories import NoteFactory
from apps.applications.models import ApplicationTag, Note, Tag
from apps.applications.tests.conftest import BASE, SALARY
from core import storage
from core.models import Event
from core.testing.asserts import (
    assert_masked_email,
    assert_other_company_denied,
    assert_permission_matrix,
    assert_problem,
)

pytestmark = pytest.mark.django_db


def post(client, path, data=None, **extra):
    return client.post(f"{BASE}/{path}", data or {}, format="json", **extra)


# --- notes -----------------------------------------------------------------------------------


def test_add_and_list_notes_newest_first(w, api):
    client = api(w.rec)
    first = post(client, f"applications/{w.a1.pk}/notes", {"body": "Spoke on the phone."})
    assert first.status_code == 201, first.content
    post(client, f"applications/{w.a1.pk}/notes", {"body": "Second call."})
    rows = client.get(f"{BASE}/applications/{w.a1.pk}/notes").json()["results"]
    assert [r["body"] for r in rows] == ["Second call.", "Spoke on the phone."]
    assert rows[0]["author"]["name"] == w.rec.full_name


def test_note_text_is_stored_encrypted_and_never_in_the_event_log(w, api):
    post(api(w.rec), f"applications/{w.a1.pk}/notes", {"body": "Mentioned a family illness."})
    with connection.cursor() as cursor:
        cursor.execute("SELECT body FROM applications_note")
        [(raw,)] = cursor.fetchall()
    assert b"illness" not in bytes(raw)
    events = Event.objects.filter(event_type="applications.note.added")
    assert events.count() == 1
    assert "illness" not in json.dumps(events.get().payload)


def test_notes_are_append_only_there_is_no_edit_or_delete(w, api):
    note = NoteFactory(application=w.a1)
    client = api(w.hr)
    for method in ("put", "patch", "delete"):
        resp = getattr(client, method)(f"{BASE}/applications/{w.a1.pk}/notes/{note.pk}")
        assert resp.status_code in (404, 405)


def test_note_replay_with_the_same_key_creates_one_note(w, api):
    client = api(w.rec)
    for _ in range(2):
        resp = post(
            client,
            f"applications/{w.a1.pk}/notes",
            {"body": "Once."},
            HTTP_IDEMPOTENCY_KEY="note-key-0001",
        )
        assert resp.status_code == 201
    assert Note.objects.filter(application=w.a1).count() == 1


def test_note_needs_text(w, api):
    assert_problem(
        post(api(w.rec), f"applications/{w.a1.pk}/notes", {"body": "   "}), 400, "VALIDATION_ERROR"
    )
    assert_problem(
        post(api(w.rec), f"applications/{w.a1.pk}/notes", {"body": "x" * 5001}),
        400,
        "VALIDATION_ERROR",
    )


def test_panel_member_may_note_on_a_panel_job_only(w, api):
    client = api(w.panel_user)
    assert (
        post(client, f"applications/{w.ap_live.pk}/notes", {"body": "Strong answers."}).status_code
        == 201
    )
    assert client.get(f"{BASE}/applications/{w.ap_live.pk}/notes").status_code == 200
    assert_problem(
        post(client, f"applications/{w.ap_none.pk}/notes", {"body": "x"}), 404, "NOT_FOUND"
    )
    assert_problem(post(client, f"applications/{w.a1.pk}/notes", {"body": "x"}), 404, "NOT_FOUND")


def test_notes_permissions_and_company(w, api, outsider, foreign):
    url = f"{BASE}/applications/{w.a1.pk}/notes"
    assert_permission_matrix(url, "get", allowed=[w.hr, w.rec, w.hm], denied=[])
    assert_problem(api(w.nobody).get(url), 404, "NOT_FOUND")  # nothing in scope: not even visible
    assert_other_company_denied(api(outsider), "get", url)
    assert_problem(
        post(api(w.hr), f"applications/{foreign.pk}/notes", {"body": "x"}), 404, "NOT_FOUND"
    )
    assert api(w.hm).get(f"{BASE}/applications/{w.a2.pk}/notes").status_code == 404


def test_notes_never_appear_in_list_detail_or_export(w, api):
    NoteFactory(application=w.a1, body="SECRET-NOTE-TEXT")
    for who in (w.hr, w.rec, w.hm):
        client = api(who)
        for url in (
            f"{BASE}/applications",
            f"{BASE}/applications/{w.a1.pk}",
            f"{BASE}/applications/{w.a1.pk}/answers",
        ):
            assert "SECRET-NOTE-TEXT" not in client.get(url).content.decode()
    export = api(w.hr).get(f"{BASE}/applications/export?format=csv")
    assert export.status_code == 200 and "SECRET-NOTE-TEXT" not in export.content.decode()


# --- tags ------------------------------------------------------------------------------------


def test_add_tag_is_get_or_create_and_repeat_is_a_noop(w, api):
    client = api(w.rec)
    resp = post(client, f"applications/{w.a1.pk}/tags", {"name": "  Strong   Fit "})
    assert resp.status_code == 201 and [t["name"] for t in resp.json()["tags"]] == ["Strong Fit"]
    post(client, f"applications/{w.a1.pk}/tags", {"name": "strong fit"})  # same tag, other case
    post(client, f"applications/{w.a2.pk}/tags", {"name": "STRONG FIT"})
    assert Tag.objects.filter(company=w.company).count() == 1
    assert ApplicationTag.objects.filter(application=w.a1).count() == 1
    assert (
        Event.objects.filter(event_type="applications.tag.added").count() == 2
    )  # no event for the repeat


def test_tag_replay_with_the_same_key(w, api):
    client = api(w.rec)
    for _ in range(2):
        post(
            client,
            f"applications/{w.a1.pk}/tags",
            {"name": "keen"},
            HTTP_IDEMPOTENCY_KEY="tag-key-00001",
        )
    assert ApplicationTag.objects.filter(application=w.a1).count() == 1


def test_remove_tag_and_tag_list(w, api):
    client = api(w.rec)
    tag_id = post(client, f"applications/{w.a1.pk}/tags", {"name": "keen"}).json()["tags"][0]["id"]
    listing = client.get(f"{BASE}/tags").json()["results"]
    assert listing == [{"id": tag_id, "name": "keen", "uses": 1}]
    resp = client.delete(f"{BASE}/applications/{w.a1.pk}/tags/{tag_id}")
    assert resp.status_code == 200 and resp.json()["tags"] == []
    assert Event.objects.filter(event_type="applications.tag.removed").count() == 1
    again = client.delete(f"{BASE}/applications/{w.a1.pk}/tags/{tag_id}")
    assert (
        again.status_code == 200
        and Event.objects.filter(event_type="applications.tag.removed").count() == 1
    )


def test_tag_validation_and_permissions(w, api, outsider):
    client = api(w.rec)
    assert_problem(
        post(client, f"applications/{w.a1.pk}/tags", {"name": " "}), 400, "VALIDATION_ERROR"
    )
    assert_problem(
        post(client, f"applications/{w.a1.pk}/tags", {"name": "x" * 61}), 400, "VALIDATION_ERROR"
    )
    assert (
        api(w.panel_user)
        .post(f"{BASE}/applications/{w.ap_live.pk}/tags", {"name": "x"}, format="json")
        .status_code
        == 403
    )
    assert_problem(post(api(w.hm), f"applications/{w.a2.pk}/tags", {"name": "x"}), 404, "NOT_FOUND")
    assert_other_company_denied(
        api(outsider), "post", f"{BASE}/applications/{w.a1.pk}/tags", {"name": "x"}
    )


def test_tags_are_company_scoped(w, api, other_company):
    from apps.applications.factories import TagFactory

    TagFactory(company=other_company, name="elsewhere")
    post(api(w.rec), f"applications/{w.a1.pk}/tags", {"name": "keen"})
    names = [t["name"] for t in api(w.rec).get(f"{BASE}/tags").json()["results"]]
    assert names == ["keen"]


# --- history ---------------------------------------------------------------------------------


def test_history_lists_stage_changes_in_plain_language(w, api):
    client = api(w.hr)
    post(client, f"applications/{w.a1.pk}/move", {"toStage": "screening"})
    post(client, f"applications/{w.a1.pk}/reject", {"rejectionReasonId": str(w.reason.pk)})
    post(client, f"applications/{w.a1.pk}/notes", {"body": "A note"})
    client.get(f"{BASE}/applications/{w.a1.pk}")  # logs a contact view, which history hides
    items = client.get(f"{BASE}/history/application/{w.a1.pk}").json()["results"]
    summaries = [i["summary"] for i in items]
    assert "Moved from Applied to Screening" in summaries
    assert "Moved from Screening to Rejected" in summaries
    assert "Added an internal note" in summaries
    assert not any(i["eventType"].startswith("pii.") for i in items)
    moved = next(i for i in items if i["summary"] == "Moved from Applied to Screening")
    assert moved["changes"]["stage"] == {"before": "Applied", "after": "Screening"}
    assert moved["actorLabel"]
    text = json.dumps(items)
    assert "A note" not in text and 'applied"' not in text.replace("Applied", "")


def test_history_is_gated_by_the_registry_and_scoping(w, api, outsider, foreign):
    url = f"{BASE}/history/application/{w.a1.pk}"
    assert api(w.rec).get(url).status_code == 200
    assert_problem(api(w.hm).get(f"{BASE}/history/application/{w.a2.pk}"), 404, "NOT_FOUND")
    assert_problem(
        api(w.panel_user).get(f"{BASE}/history/application/{w.ap_none.pk}"), 404, "NOT_FOUND"
    )
    assert api(w.panel_user).get(f"{BASE}/history/application/{w.ap_live.pk}").status_code == 200
    assert_problem(api(w.hr).get(f"{BASE}/history/nothing/{w.a1.pk}"), 404, "NOT_FOUND")
    assert_problem(api(w.hr).get(f"{BASE}/history/application/{foreign.pk}"), 404, "NOT_FOUND")
    assert_other_company_denied(api(outsider), "get", url)
    assert_problem(api(w.nobody).get(url), 404, "NOT_FOUND")


# --- resume files ----------------------------------------------------------------------------


def make_resume(w, application):
    return storage.put_file(
        data=b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF",
        filename="cv.pdf",
        allowed={"pdf"},
        max_bytes=5 * 1024 * 1024,
        owner_type="application.resume",
        owner_id=application.pk,
        company=w.company,
        kind="resume",
        actor=None,
    )


def test_resume_file_follows_the_applications_visibility(w, api, outsider):
    document = make_resume(w, w.a1)
    view = f"{BASE}/documents/{document.pk}/view"
    for user in (w.hr, w.rec, w.hm):
        assert api(user).get(view).status_code == 200
    assert api(w.panel_user).get(view).status_code == 403  # not on a panel job's applicant
    assert api(w.nobody).get(view).status_code == 403
    assert api(outsider).get(view).status_code in (403, 404)
    live = make_resume(w, w.ap_live)
    assert api(w.panel_user).get(f"{BASE}/documents/{live.pk}/view").status_code == 200
    # printing needs applications.print, which a panel member holds on their job
    assert api(w.panel_user).post(f"{BASE}/documents/{live.pk}/printed").status_code == 204


# --- export ----------------------------------------------------------------------------------


def sheet(resp):
    assert resp.status_code == 200, resp.content[:300]
    ws = load_workbook(io.BytesIO(resp.content)).active
    rows = list(ws.iter_rows(values_only=True))
    return rows[0], rows[1:]


def test_export_masks_contact_for_a_recruiter_and_never_has_compensation_or_notes(w, api):
    NoteFactory(application=w.a1, body="SECRET-NOTE-TEXT")
    resp = api(w.rec).get(f"{BASE}/applications/export?format=xlsx")
    assert "Applicants_VDTC_" in resp["Content-Disposition"] and resp[
        "Content-Disposition"
    ].endswith('.xlsx"')
    header, rows = sheet(resp)
    assert header[:2] == ("Application no.", "Candidate")
    mine = next(r for r in rows if r[0] == w.a1.number)
    assert_masked_email(mine[2])
    assert mine[3].startswith(
        "(+91) •••••"
    )  # the phone is bracketed so the exporter keeps it clean
    assert (
        "9,50,000" not in str(rows)
        and "SECRET-NOTE-TEXT" not in str(rows)
        and SALARY not in str(rows)
    )
    assert Event.objects.filter(event_type="pii.contact_viewed").count() == 0
    assert Event.objects.filter(event_type="export.downloaded").count() == 1


def test_export_unmasked_for_hr_admin_logs_one_contact_event(w, api):
    resp = api(w.hr).get(f"{BASE}/applications/export?format=csv")
    text = resp.content.decode("utf-8-sig")
    assert w.a1.candidate.email in text and SALARY not in text
    assert f"(+91) {w.a1.candidate.phone[3:]}" in text
    assert Event.objects.filter(event_type="pii.contact_viewed").count() == 1


def test_export_without_contact_columns_logs_no_contact_event(w, api):
    resp = api(w.hr).get(f"{BASE}/applications/export?format=csv&columns=number,stage")
    assert w.a1.candidate.email not in resp.content.decode("utf-8-sig")
    assert Event.objects.filter(event_type="pii.contact_viewed").count() == 0


def test_export_escapes_formulas_and_applies_filters(w, api):
    w.a2.candidate.full_name = '=HYPERLINK("http://evil")'
    w.a2.candidate.save()
    header, rows = sheet(api(w.hr).get(f"{BASE}/applications/export?format=xlsx&stage=applied"))
    names = [r[1] for r in rows]
    assert '\'=HYPERLINK("http://evil")' in names
    assert all(r[6] == "Applied" for r in rows)
    assert len(rows) == 4  # a1, a2, an and ap_none (a panel job's, still the HR admin's)
    _, only_j1 = sheet(api(w.hr).get(f"{BASE}/applications/export?format=xlsx&job={w.j1.pk}"))
    assert [r[0] for r in only_j1] == [w.a1.number]


def test_export_permissions_and_scope(w, api, outsider):
    url = f"{BASE}/applications/export?format=csv"
    assert_permission_matrix(
        url, "get", allowed=[w.hr, w.rec, w.hm], denied=[w.panel_user, w.nobody]
    )
    assert_other_company_denied(api(outsider), "get", url)
    _, rows = sheet(api(w.hm).get(f"{BASE}/applications/export?format=xlsx"))
    assert {r[0] for r in rows} == {w.a1.number, w.an.number}
    assert api(w.hr).get(f"{BASE}/applications/export?format=pdf").status_code == 400
    assert api(w.hr).get(f"{BASE}/applications/export?columns=salary").status_code == 400


def test_board_columns_counts_and_scoping(w, api):
    body = api(w.hr).get(f"{BASE}/applications/board?job={w.jp.pk}").json()
    stages = [c["stage"] for c in body["columns"]]
    assert stages == [
        "applied",
        "screening",
        "shortlisted",
        "interview",
        "documents",
        "offer",
        "hired",
    ]
    by = {c["stage"]: c for c in body["columns"]}
    assert by["applied"]["movable"] and not by["interview"]["movable"]
    assert by["interview"]["count"] == 1 and by["applied"]["count"] == 1
    assert by["applied"]["cards"][0]["number"] == w.ap_none.number
    assert api(w.hm).get(f"{BASE}/applications/board?job={w.j2.pk}").status_code == 404
    assert api(w.panel_user).get(f"{BASE}/applications/board?job={w.jp.pk}").status_code == 403
    assert api(w.hr).get(f"{BASE}/applications/board").status_code == 400
