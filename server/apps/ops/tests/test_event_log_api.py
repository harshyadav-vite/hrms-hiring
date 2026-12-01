"""Event log viewer: permissions, filters across partitions, redaction and export."""

from __future__ import annotations

import csv
import datetime as dt
import io
import json

import pytest
from django.utils import timezone
from openpyxl import load_workbook

from core.events import record_event
from core.logging import REDACT_KEYS
from core.models import Event
from core.testing.asserts import assert_problem

pytestmark = pytest.mark.django_db

URL = "/api/v1/admin/events"
SECRET = "hunter2-SECRET-value"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def make_event(**kw) -> Event:
    defaults = dict(event_type="jobs.job.published", actor_label="Test User", source="api")
    defaults.update(kw)
    return Event.objects.create(**defaults)


# --- permissions ---


@pytest.mark.parametrize("url", [URL, URL + "/export"])
def test_events_are_technical_admin_only(
    api, anon_api, tech_admin, make_user, company, other_company, url
):
    make_event()
    assert api(tech_admin).get(url).status_code == 200
    assert_problem(anon_api.get(url), 401, "NOT_AUTHENTICATED")
    for co in (company, other_company):
        for role in ("hr_admin", "recruiter", "hiring_manager", "panel_member"):
            user = make_user(company=co, roles=[role])
            assert_problem(api(user).get(url), 403, "FORBIDDEN")


# --- list and filters ---


def test_list_payload_has_summary_and_payload(api, tech_admin, company):
    record_event(
        event_type="export.downloaded", actor=tech_admin, company=company,
        payload={"screen": "Applicants", "row_count": 7}, source="api",
    )  # fmt: skip
    row = api(tech_admin).get(URL).json()["results"][0]
    assert row["eventType"] == "export.downloaded"
    assert row["summary"] == "Exported Applicants (7 rows)"
    assert row["companyCode"] == "VDTC" and row["isPrivileged"] is True
    assert row["actorLabel"]
    assert json.loads(row["payloadJson"]) == {"screen": "Applicants", "row_count": 7}


def test_filters_company_actor_type_prefix_subject_source_privileged_dates(
    api, tech_admin, company, other_company, hr_admin
):
    now = timezone.now()
    a = make_event(
        company=company, actor=hr_admin, event_type="requisitions.requisition.approved",
        subject_type="requisitions.requisition", source="api", occurred_at=now,
    )  # fmt: skip
    b = make_event(
        company=other_company, event_type="jobs.job.published", source="system",
        is_privileged=True, occurred_at=now - dt.timedelta(days=3),
    )  # fmt: skip
    client = api(tech_admin)

    def ids(query: str) -> set[str]:
        resp = client.get(f"{URL}?{query}")
        assert resp.status_code == 200, resp.content
        return {r["id"] for r in resp.json()["results"]}

    assert ids(f"company={company.id}") == {str(a.id)}
    assert ids(f"company={other_company.id}") == {str(b.id)}
    assert ids(f"actor={hr_admin.id}") == {str(a.id)}
    assert ids("eventType=requisitions.") == {str(a.id)}
    assert ids("eventType=jobs.,requisitions.") == {str(a.id), str(b.id)}
    assert ids("subjectType=requisitions.requisition") == {str(a.id)}
    assert ids("source=system") == {str(b.id)}
    assert ids("privileged=true") == {str(b.id)}
    day = (now - dt.timedelta(days=3)).astimezone(IST)
    assert ids(f"occurred_from={day:%Y-%m-%d}&occurred_to={day:%Y-%m-%d}") == {str(b.id)}
    assert ids("search=requisition") == {str(a.id)}
    assert client.get(f"{URL}?company=not-a-uuid").status_code == 400
    assert client.get(f"{URL}?privileged=maybe").status_code == 400
    assert client.get(f"{URL}?sort=bogus").status_code == 400


def test_company_filter_works_across_partitions(api, tech_admin, company, other_company):
    """Events in different monthly partitions (and the DEFAULT one) are all found."""
    from core.event_partitions import create_partition

    far = dt.datetime(2031, 3, 15, 10, tzinfo=dt.UTC)  # no partition for it: DEFAULT catches it
    create_partition(dt.date(2030, 1, 1))
    in_partition = dt.datetime(2030, 1, 10, 10, tzinfo=dt.UTC)
    e1 = make_event(company=company, occurred_at=far)
    e2 = make_event(company=company, occurred_at=in_partition)
    e3 = make_event(company=company, occurred_at=timezone.now())
    make_event(company=other_company, occurred_at=in_partition)
    body = api(tech_admin).get(f"{URL}?company={company.id}&pageSize=25").json()
    assert body["count"] == 3
    assert [r["id"] for r in body["results"]] == [str(e1.id), str(e2.id), str(e3.id)]


def test_pagination_cursor_walks_all_events(api, tech_admin):
    base = timezone.now()
    for i in range(30):
        make_event(occurred_at=base - dt.timedelta(minutes=i), event_type=f"x.y.e{i:02d}")
    client = api(tech_admin)
    first = client.get(f"{URL}?pageSize=25").json()
    assert len(first["results"]) == 25 and first["nextCursor"]
    second = client.get(f"{URL}?pageSize=25&cursor={first['nextCursor']}").json()
    assert len(second["results"]) == 5 and second["nextCursor"] is None


def test_viewer_redacts_secrets_even_if_a_row_was_written_raw(api, tech_admin):
    make_event(payload={"password": SECRET, "nested": {"api_token": SECRET}, "note": "ok"})
    body = api(tech_admin).get(URL).json()
    assert SECRET not in str(body)
    payload = json.loads(body["results"][0]["payloadJson"])
    assert payload["password"] == "[redacted]" and payload["note"] == "ok"


def test_payload_strings_are_returned_as_data_not_html(api, tech_admin):
    make_event(payload={"after": {"name": "<script>alert(1)</script>"}})
    resp = api(tech_admin).get(URL)
    assert resp["Content-Type"].startswith("application/json")
    stored = json.loads(resp.json()["results"][0]["payloadJson"])
    assert stored["after"]["name"] == "<script>alert(1)</script>"


# --- export ---


def _rows_xlsx(resp):
    wb = load_workbook(io.BytesIO(resp.content))
    return [[c.value for c in row] for row in wb.active.iter_rows()]


def test_export_xlsx_and_csv_with_redacted_payloads_and_audit(api, tech_admin, company):
    make_event(company=company, payload={f"{key}_value": SECRET for key in REDACT_KEYS} | {"ok": 1})
    make_event(company=company, event_type="=cmd|calc", actor_label="@evil")
    client = api(tech_admin)
    resp = client.get(f"{URL}/export?format=xlsx&company={company.id}")
    assert resp.status_code == 200 and "spreadsheetml" in resp["Content-Type"]
    assert resp["Content-Disposition"].startswith('attachment; filename="EventLog_ALL_')
    assert resp["X-Content-Type-Options"] == "nosniff"
    rows = _rows_xlsx(resp)
    assert rows[0][3] == "Event" and len(rows) == 3
    flat = str(rows)
    assert SECRET not in flat and "'=cmd|calc" in flat and "'@evil" in flat  # formula-safe
    csv_resp = client.get(f"{URL}/export?format=csv")
    text = csv_resp.content.decode("utf-8-sig")
    assert SECRET not in text and "[redacted]" in text
    parsed = list(csv.reader(io.StringIO(text)))
    assert parsed[0][0] == "When (IST)"
    audit = Event.objects.filter(event_type="export.downloaded").order_by("occurred_at")
    assert audit.count() == 2
    first = audit[0].payload
    assert first["screen"] == "Event log" and first["row_count"] == 2 and first["format"] == "xlsx"
    assert first["filters"] == {"company": str(company.id)}


def test_export_never_contains_any_redact_keys_value(api, tech_admin):
    payload = {key: SECRET for key in REDACT_KEYS}
    payload["deep"] = {key: SECRET for key in REDACT_KEYS}
    make_event(payload=payload)
    csv_text = api(tech_admin).get(f"{URL}/export?format=csv").content.decode("utf-8-sig")
    assert SECRET not in csv_text
    xlsx = api(tech_admin).get(f"{URL}/export?format=xlsx")
    assert SECRET not in str(_rows_xlsx(xlsx))


def test_export_validates_format_and_row_cap(api, tech_admin, monkeypatch):
    from apps.ops import views

    client = api(tech_admin)
    assert_problem(client.get(f"{URL}/export?format=pdf"), 400, "VALIDATION_ERROR")
    make_event()
    make_event()
    monkeypatch.setattr(views, "EXPORT_ROW_CAP", 1)
    assert_problem(client.get(f"{URL}/export"), 400, "TOO_MANY_ROWS")


def test_company_slug_filter_for_the_screen(api, tech_admin, company, other_company):
    a = make_event(company=company)
    make_event(company=other_company)
    body = api(tech_admin).get(f"{URL}?companySlug={company.slug}").json()
    assert [r["id"] for r in body["results"]] == [str(a.id)]
