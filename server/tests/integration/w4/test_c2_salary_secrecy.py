"""C2 (U30): the negotiated salary never leaves the HR admin's reads.

After a real forward of ``AMOUNT`` by panel member A and a walk to Hired (``run_to_hired``), the
figure is scanned in every company GET of the W4 apps (applications, interviews, assessments,
printing, documents, offers, messaging, search) for five roles: recruiter, hiring manager, panel A,
panel B and the HR admin. Only ``GET .../negotiated-salary`` and the hiring record PDF may carry the
figure, and only for the HR admin. The scan also covers exports (xlsx/csv bytes), print-sheet JSON,
every outbound message, every notification, every event payload and the log files written during the
test. Positive controls prove the scan can see the figure where it is allowed.
"""

from __future__ import annotations

import io

import pytest

from apps.assessments.models import AssessmentFile
from apps.documents.models import ChecklistTemplate
from apps.interviews.models import NegotiatedSalary
from apps.notifications.models import Notification
from core import logging as hlog
from core.models import Event, OutboundMessage
from core.pdf import pdf_text
from tests.integration.route_spec import iter_routes
from tests.integration.w4.helpers import AMOUNT, base, run_to_hired

pytestmark = pytest.mark.django_db

W4_MODULES = (
    "apps.applications.",
    "apps.interviews.",
    "apps.assessments.",
    "apps.printing.",
    "apps.documents.",
    "apps.offers.",
    "apps.messaging.",
    "apps.search.",
)
MARKERS = ["987654", "9,87,654", "987,654", "zq81"]  # the figure, its Indian groupings, the note
NOTE = "Includes the travel allowance zq81"
ALLOWED = {
    ("hr", "interviews:application-negotiated-salary"),
    ("hr", "offers:hiring-record"),
}
SEARCH_TERM = "Asha"


@pytest.fixture
def hired(world, api, on_commit):
    """Asha is Hired; the salary was forwarded by panel A with a note carrying ``zq81``."""
    result = run_to_hired(api, world, on_commit)
    salary = NegotiatedSalary.objects.filter(application=world.a).order_by("-created_at").first()
    assert salary is not None and int(salary.amount_enc) == AMOUNT
    return world, result


@pytest.fixture
def log_dir(tmp_path, settings):
    """App log files go to ``tmp_path`` for the whole test (the test settings write none)."""
    settings.LOG_FILE_DIR = str(tmp_path)
    hlog.configure_logging(force=True)
    yield tmp_path
    settings.LOG_FILE_DIR = ""
    hlog.configure_logging(force=True)


# --- helpers ----------------------------------------------------------------------------------------


def company_get_routes():
    return [
        r
        for r in iter_routes()
        if r.pattern.startswith("api/v1/c/<slug:company>/")
        and r.view_module.startswith(W4_MODULES)
        and "GET" in r.methods
    ]


def param_value(route, name: str, world, hired_pdf_ids: dict):
    """The id a W4 GET route needs, read from the database for ``world``'s company."""
    if name == "company":
        return world.company.slug
    if name == "job_id":
        return world.job.pk
    if name == "template_id":
        template = ChecklistTemplate.objects.filter(company=world.company).first()
        if template is None:
            from apps.documents.factories import ChecklistTemplateFactory

            template = ChecklistTemplateFactory(company=world.company)
        return template.pk
    if name == "file_id":
        return AssessmentFile.objects.filter(assessment__job_post=world.job).first().pk
    if name == "tag_id":
        from apps.applications.factories import TagFactory

        return TagFactory(company=world.company).pk
    if name == "subject_type":
        return "applications.application"
    if name == "email_type":
        return "offer_letter"
    if name == "id":
        n = route.name
        if n.startswith("interviews:interview-") or n == "interviews:interview":
            return world.iv_a.pk
        if (
            n == "interviews:batch"
            or n.startswith("assessments:batch")
            or n.startswith("printing:batch")
        ):
            return world.batch.pk
        if n.startswith("offers:template") and n != "offers:templates":
            return world.template.pk
        if n == "offers:letters" or n == "offers:letter-preview":
            return world.a.pk
        if n.startswith("messaging:message") and n != "messaging:messages":
            from core.models import OutboundMessage as Msg

            return Msg.objects.filter(application_id=world.a.pk).first().pk
        if n.startswith("messaging:application"):
            return world.a.pk
        if n.startswith("documents:checklist-template"):
            return param_value(route, "template_id", world, hired_pdf_ids)
        return world.a.pk  # applications:*, interviews:application-*, assessments:application-*
    raise KeyError(f"no id mapping for <{name}> in {route.name}; add it to param_value")


def text_of(resp) -> str:
    """Everything a response carries as text: JSON and text bodies, PDF pages, xlsx cells."""
    ctype = resp.get("Content-Type", "")
    if "pdf" in ctype:
        return "\n".join(pdf_text(resp.content))
    if "spreadsheetml" in ctype:
        from openpyxl import load_workbook

        book = load_workbook(io.BytesIO(resp.content), read_only=True)
        cells = [
            str(v)
            for sheet in book.worksheets
            for row in sheet.iter_rows(values_only=True)
            for v in row
            if v is not None
        ]
        return "\n".join(cells)
    return resp.content.decode("utf-8", "replace")


def leaks_in(text: str) -> list[str]:
    return [m for m in MARKERS if m in text]


def model_text(instance) -> str:
    return " ".join(str(getattr(instance, f.attname, "")) for f in instance._meta.concrete_fields)


# --- the sweeps -------------------------------------------------------------------------------------


def test_the_sweep_enumerates_the_w4_company_reads(hired):
    names = {r.name for r in company_get_routes()}
    assert {
        "applications:application",
        "interviews:batch",
        "interviews:application-negotiated-salary",
        "assessments:batch-results",
        "printing:application-sheet",
        "printing:batch-sheets",
        "printing:batch-resumes",
        "documents:job-checklist",
        "offers:letters",
        "offers:hiring-record",
        "messaging:log",
        "search:search",
    } <= names
    assert len(names) >= 30, sorted(names)


def test_no_w4_company_read_leaks_the_salary_to_a_role_outside_the_hr_admin(log_dir, hired, api):
    """Every GET of every W4 route, five roles, the figure in no body except the two allowed reads."""
    w, _result = hired
    users = {
        "recruiter": w.recruiter,
        "hm": w.hm,
        "panel_a": w.panel_a,
        "panel_b": w.panel_b,
        "hr": w.hr,
    }
    routes = company_get_routes()
    unmapped: list[str] = []
    leaks: list[str] = []
    server_errors: list[str] = []
    hr_salary_reads = 0
    checked = 0
    viewed_before = Event.objects.filter(event_type="salary.viewed").count()

    for route in routes:
        try:
            values = {name: param_value(route, name, w, {}) for name in route.params}
        except KeyError as exc:
            unmapped.append(str(exc))
            continue
        url = route.url(**values)
        if route.name == "search:search":
            url = f"{url}?search={SEARCH_TERM}"
        for label, user in users.items():
            resp = api(user).get(url)
            checked += 1
            if resp.status_code >= 500:
                server_errors.append(f"{label} {route.name}: {resp.status_code}")
            if label == "hr" and route.name == "interviews:application-negotiated-salary":
                hr_salary_reads += 1
            found = leaks_in(text_of(resp))
            if found and (label, route.name) not in ALLOWED:
                leaks.append(f"{label} {route.name}: {found}")

    assert not unmapped, unmapped
    assert checked >= 5 * 30, checked  # every route, five roles
    assert not server_errors, server_errors[:10]
    assert not leaks, leaks[:20]

    # every HR-admin read of the negotiated salary is audited, one event per call
    viewed_after = Event.objects.filter(event_type="salary.viewed").count()
    assert viewed_after - viewed_before == hr_salary_reads

    # the exports, the outbound messages, the notifications, the events and the logs
    for message in OutboundMessage.objects.all():
        assert not leaks_in(model_text(message)), f"message {message.pk}"
    for note in Notification.objects.all():
        assert not leaks_in(model_text(note)), f"notification {note.pk}"
    for event in Event.objects.all():
        assert not leaks_in(model_text(event)), f"event {event.event_type}"
    for path in log_dir.rglob("*"):
        if path.is_file():
            text = path.read_text(encoding="utf-8", errors="replace")
            assert not leaks_in(text), f"log file {path.name} carries the figure"


def test_the_salary_is_in_the_hr_admins_own_read(hired, api):
    """Positive control: the HR admin reads the figure, the note and the forwarder."""
    w, _result = hired
    resp = api(w.hr).get(f"{base(w.company)}/applications/{w.a.pk}/negotiated-salary")
    assert resp.status_code == 200
    body = resp.json()
    assert body["entries"][0]["amount"] == AMOUNT
    assert body["entries"][0]["isLatest"] is True
    assert NOTE in body["entries"][0]["note"]
    assert "987654" in text_of(resp)


def test_the_hiring_record_pdf_carries_the_figure_for_the_hr_admin_only(hired, api):
    """Positive control: the record (HR admin) prints the pay; the hiring manager gets no record."""
    w, _result = hired
    record = api(w.hr).get(f"{base(w.company)}/applications/{w.a.pk}/hiring-record.pdf")
    assert record.status_code == 200 and record["Content-Type"] == "application/pdf"
    assert "9,87,654" in text_of(record)
    refused = api(w.hm).get(f"{base(w.company)}/applications/{w.a.pk}/hiring-record.pdf")
    assert refused.status_code in (403, 404)
    assert not leaks_in(text_of(refused))


def test_every_hr_admin_read_records_one_salary_viewed_event(hired, api):
    w, _result = hired
    url = f"{base(w.company)}/applications/{w.a.pk}/negotiated-salary"
    before = Event.objects.filter(event_type="salary.viewed").count()
    api(w.hr).get(url)
    api(w.hr).get(url)
    assert Event.objects.filter(event_type="salary.viewed").count() == before + 2
    refused = api(w.recruiter).get(url)
    assert refused.status_code == 403
    assert Event.objects.filter(event_type="salary.viewed").count() == before + 2


def test_the_forward_and_the_stored_row_hold_the_figure_only_in_the_model(hired):
    """The figure is stored encrypted on the model; no event or message carries it (C2 sanity)."""
    w, _result = hired
    assert NegotiatedSalary.objects.filter(application=w.a).count() == 1
    for event in Event.objects.filter(event_type__startswith="interviews.salary"):
        assert not leaks_in(model_text(event))
