"""C1 public leak sweep (U24): every public URL, called with valid inputs, on a fully populated job.

A fully populated job carries requisition budget, test set (instructions, papers and answer key),
panel, checklist, offer template, and an application with knockout flags, tags, a note, a score and
an offer letter. Every marker below is a value only an internal screen may show. No public response
and no OutboundMessage may contain one, and every JSON body must pass ``assert_no_internal_fields``.
"""

from __future__ import annotations

import uuid

import pytest

from apps.applications.factories import ApplicationTagFactory, NoteFactory, TagFactory
from apps.applications.pipeline import build_full_pipeline
from apps.assessments.factories import make_document
from apps.assessments.models import AssessmentFile
from core.models import OutboundMessage
from core.testing.asserts import assert_no_internal_fields
from tests.integration.route_spec import iter_routes
from tests.integration.w2.helpers import pdf_bytes

pytestmark = pytest.mark.django_db

EMAIL = "candidate.u24@example.test"
MARKERS = [
    "U24-PAPER-LABEL",
    "U24-KEY-LABEL",
    "U24-TEST-INSTRUCTIONS",
    "U24-INTERNAL-NOTE",
    "U24-TAG-NAME",
    "U24-KNOCKOUT-REASON",
    "7654321",  # requisition budget min
    "7654399",  # requisition budget max
    "1234567",  # salary max (show_salary is off in the sweep job)
]
PUBLIC_ROUTES = {
    "companies:public-logo",
    "candidates:public-company",
    "candidates:public-jobs",
    "candidates:public-job",
    "candidates:otp-send",
    "candidates:otp-verify",
    "candidates:apply-upload",
    "candidates:apply-submit",
    "candidates:status",
    "candidates:status-withdraw",
    "candidates:status-otp-send",
    "candidates:status-otp-verify",
    "messaging:whatsapp-webhook",
    "documents:public-section",
    "documents:public-upload",
    "documents:public-value",
    "documents:public-remove-file",
    "documents:public-file",
    "documents:public-submit",
    "interviews:public-ics",
    "interviews:public-confirm",
    "interviews:public-decline",
    "offers:public-section",
    "offers:public-pdf",
    "offers:public-accept",
    "offers:public-decline",
}


@pytest.fixture
def leaky(company, attach_logo, pdf_document):
    """A published job with every internal record a public page could leak."""
    p = build_full_pipeline("offer", company=company)
    job = p.job
    req = job.requisition
    req.budget_min, req.budget_max = 7654321, 7654399
    req.save(update_fields=["budget_min", "budget_max"])
    job.salary_min, job.salary_max, job.show_salary = 800001, 1234567, False
    job.visibility = "public"
    job.save(update_fields=["salary_min", "salary_max", "show_salary", "visibility"])
    p.assessment.instructions = "U24-TEST-INSTRUCTIONS"
    p.assessment.save(update_fields=["instructions"])
    AssessmentFile.objects.create(
        assessment=p.assessment,
        label="U24-PAPER-LABEL",
        kind="paper",
        document=make_document(company, owner_type="assessments.file", data=pdf_bytes()),
    )
    AssessmentFile.objects.create(
        assessment=p.assessment,
        label="U24-KEY-LABEL",
        kind="answer_key",
        document=make_document(company, owner_type="assessments.file", name="key.pdf"),
    )
    app = p.application
    app.knockout_flags = [{"question": "qnotice1", "reason": "U24-KNOCKOUT-REASON"}]
    app.save(update_fields=["knockout_flags"])
    NoteFactory(application=app, body="U24-INTERNAL-NOTE")
    ApplicationTagFactory(application=app, tag=TagFactory(company=company, name="U24-TAG-NAME"))
    return p


def status_token(p) -> str:
    from apps.candidates.status_links import status_link_for

    return status_link_for(p.application).rsplit("/status/", 1)[1]


def probes(p) -> dict[str, tuple[str, str, dict | None]]:
    slug = p.company.slug
    job_slug = p.job.slug
    return {
        "companies:public-logo": ("get", f"/api/v1/public/companies/{slug}/logo", None),
        "candidates:public-company": ("get", f"/api/v1/public/companies/{slug}", None),
        "candidates:public-jobs": ("get", f"/api/v1/public/companies/{slug}/jobs", None),
        "candidates:public-job": ("get", f"/api/v1/public/companies/{slug}/jobs/{job_slug}", None),
        "candidates:otp-send": (
            "post",
            "/api/v1/public/otp/send",
            {"purpose": "apply", "email": EMAIL, "jobId": str(p.job.pk)},
        ),
        "candidates:otp-verify": (
            "post",
            "/api/v1/public/otp/verify",
            {"purpose": "apply", "email": EMAIL, "jobId": str(p.job.pk), "code": "000000"},
        ),
        # U20: no apply token / no trusted device, so these answer with their refusal; the populated
        # status payload itself is checked with a trusted device below
        "candidates:apply-upload": ("post", f"/api/v1/public/jobs/{p.job.pk}/uploads", {}),
        "candidates:apply-submit": ("post", f"/api/v1/public/jobs/{p.job.pk}/apply", {}),
        "candidates:status": ("get", f"/api/v1/public/applications/{status_token(p)}", None),
        "candidates:status-withdraw": (
            "post",
            f"/api/v1/public/applications/{status_token(p)}/withdraw",
            {},
        ),
        "candidates:status-otp-send": (
            "post",
            f"/api/v1/public/applications/{status_token(p)}/otp/send",
            {},
        ),
        "candidates:status-otp-verify": (
            "post",
            f"/api/v1/public/applications/{status_token(p)}/otp/verify",
            {"code": "000000"},
        ),
        # U22: no trusted device, so these answer with their refusal; they must still not leak
        "documents:public-section": (
            "get",
            f"/api/v1/public/applications/{status_token(p)}/documents",
            None,
        ),
        "documents:public-upload": (
            "post",
            f"/api/v1/public/applications/{status_token(p)}/documents/uploads",
            {},
        ),
        "documents:public-value": (
            "post",
            f"/api/v1/public/applications/{status_token(p)}/documents/items/q1/value",
            {},
        ),
        "documents:public-remove-file": (
            "post",
            f"/api/v1/public/applications/{status_token(p)}/documents/items/q1/remove-file",
            {},
        ),
        "documents:public-file": (
            "get",
            f"/api/v1/public/applications/{status_token(p)}/documents/files/{uuid.uuid4()}",
            None,
        ),
        "documents:public-submit": (
            "post",
            f"/api/v1/public/applications/{status_token(p)}/documents/submit",
            {},
        ),
        # U21: no trusted device, so these answer with their refusal; they must still not leak
        "interviews:public-ics": (
            "get",
            f"/api/v1/public/applications/{status_token(p)}/interviews/{uuid.uuid4()}/ics",
            None,
        ),
        "interviews:public-confirm": (
            "post",
            f"/api/v1/public/applications/{status_token(p)}/interviews/{uuid.uuid4()}/confirm",
            {},
        ),
        "interviews:public-decline": (
            "post",
            f"/api/v1/public/applications/{status_token(p)}/interviews/{uuid.uuid4()}/decline",
            {"reason": "Not available"},
        ),
        # U27: no trusted device, so these answer with their refusal; they must still not leak
        "offers:public-section": (
            "get",
            f"/api/v1/public/applications/{status_token(p)}/offer",
            None,
        ),
        "offers:public-pdf": (
            "get",
            f"/api/v1/public/applications/{status_token(p)}/offer/pdf",
            None,
        ),
        "offers:public-accept": (
            "post",
            f"/api/v1/public/applications/{status_token(p)}/offer/accept",
            {"accept": True, "fullName": "Someone"},
        ),
        "offers:public-decline": (
            "post",
            f"/api/v1/public/applications/{status_token(p)}/offer/decline",
            {"reason": "No"},
        ),
        # no provider is connected, so the webhook has no valid input; it must still not leak
        "messaging:whatsapp-webhook": ("post", "/api/v1/public/webhooks/whatsapp/none", {}),
    }


def call(anon_api, method, url, body):
    if body is None:
        return getattr(anon_api, method)(url)
    return getattr(anon_api, method)(url, body, format="json")


def public_route_names() -> set[str]:
    return {r.name for r in iter_routes() if r.pattern.startswith("api/v1/public/")}


def test_every_public_route_is_in_the_sweep():
    """A public endpoint added later fails here until it is probed with valid inputs."""
    assert public_route_names() == PUBLIC_ROUTES


@pytest.mark.parametrize("name", sorted(PUBLIC_ROUTES))
def test_public_response_has_no_internal_fields(anon_api, leaky, name):
    method, url, body = probes(leaky)[name]
    resp = call(anon_api, method, url, body)
    assert resp.status_code < 500, resp.content[:300]
    if "json" in resp["Content-Type"]:
        assert_no_internal_fields(resp.json())


def test_the_sweep_reaches_a_real_answer_for_the_public_job_pages(anon_api, leaky):
    """The job pages answer 200 for a live job, so the field walk really ran on a payload."""
    for name in ("candidates:public-job", "candidates:public-jobs", "candidates:public-company"):
        method, url, body = probes(leaky)[name]
        resp = call(anon_api, method, url, body)
        assert resp.status_code == 200, (name, resp.content[:200])


def test_no_test_set_key_or_internal_marker_in_any_public_response(anon_api, leaky):
    for name, (method, url, body) in probes(leaky).items():
        if name == "companies:public-logo":
            continue
        text = call(anon_api, method, url, body).content.decode("utf-8", "replace")
        for marker in MARKERS:
            assert marker not in text, f"{marker} leaked by {name}"


def test_the_status_page_of_a_populated_application_leaks_nothing(anon_api, leaky):
    """With a trusted device the page answers 200 for an application that has scores, notes,
    tags, knockout flags and an offer; none of that, and no internal key, reaches it."""
    from apps.candidates import access

    app = leaky.application
    anon_api.cookies[access.DEVICE_COOKIE] = access.issue_device(app.candidate.email_hash)
    resp = anon_api.get(f"/api/v1/public/applications/{status_token(leaky)}")
    assert resp.status_code == 200, resp.content[:200]
    assert_no_internal_fields(resp.json())
    text = resp.content.decode("utf-8", "replace")
    for marker in MARKERS:
        assert marker not in text, f"{marker} leaked by the status page"
    withdrawn = anon_api.post(
        f"/api/v1/public/applications/{status_token(leaky)}/withdraw", {}, format="json"
    )
    assert withdrawn.status_code == 200
    assert_no_internal_fields(withdrawn.json())


def test_the_interview_card_and_answers_of_a_scheduled_round_leak_nothing(anon_api, leaky):
    """U21: with a trusted device the status page carries the interview card, and the calendar file
    and the confirm answer carry no internal marker or internal key."""
    from apps.candidates import access
    from apps.interviews.factories import InterviewFactory

    app = leaky.application
    interview = InterviewFactory(application=app, round_no=2)
    anon_api.cookies[access.DEVICE_COOKIE] = access.issue_device(app.candidate.email_hash)
    base = f"/api/v1/public/applications/{status_token(leaky)}"
    page = anon_api.get(base)
    assert page.status_code == 200, page.content[:200]
    assert_no_internal_fields(page.json())
    assert "interviews" in page.json()["sections"], "the interview card is on the status page"
    ics = anon_api.get(f"{base}/interviews/{interview.pk}/ics")
    assert ics.status_code == 200, ics.content[:200]
    confirmed = anon_api.post(f"{base}/interviews/{interview.pk}/confirm", {}, format="json")
    assert confirmed.status_code == 200, confirmed.content[:200]
    assert_no_internal_fields(confirmed.json())
    for resp in (page, ics, confirmed):
        text = resp.content.decode("utf-8", "replace")
        for marker in MARKERS:
            assert marker not in text, f"{marker} leaked by the interview page"


def test_no_marker_in_any_outbound_message(anon_api, leaky, mail_outbox):
    for _name, (method, url, body) in probes(leaky).items():
        call(anon_api, method, url, body)
    rows = list(OutboundMessage.objects.all())
    assert rows, "the OTP sends should have queued at least one message"
    for row in rows:
        blob = f"{row.subject} {row.body_text} {getattr(row, 'body_html', '')}"
        for marker in MARKERS:
            assert marker not in blob, f"{marker} in an outbound {row.email_type}"


def test_salary_range_is_hidden_until_show_salary_is_on(anon_api, leaky):
    url = f"/api/v1/public/companies/{leaky.company.slug}/jobs/{leaky.job.slug}"
    hidden = anon_api.get(url).json()
    assert not hidden.get("salaryRange")
    assert "800001" not in str(hidden) and "1234567" not in str(hidden)

    leaky.job.show_salary = True
    leaky.job.save(update_fields=["show_salary"])
    shown = anon_api.get(url).json()
    assert shown["salaryRange"] is not None
    assert "800001" in str(shown) and "1234567" in str(shown)


def test_internal_job_is_not_listed_publicly_but_paused_says_not_accepting(anon_api, leaky):
    slug = leaky.company.slug
    leaky.job.visibility = "internal"
    leaky.job.save(update_fields=["visibility"])
    listed = anon_api.get(f"/api/v1/public/companies/{slug}/jobs").json()["results"]
    assert str(leaky.job.pk) not in [r["id"] for r in listed]

    leaky.job.visibility = "public"
    leaky.job.state = "paused"
    leaky.job.save(update_fields=["visibility", "state"])
    detail = anon_api.get(f"/api/v1/public/companies/{slug}/jobs/{leaky.job.slug}").json()
    assert detail["acceptingApplications"] is False
    assert detail["notAcceptingMessage"]
    assert detail["formSchema"] is None and detail["formToken"] is None


def test_link_only_job_opens_by_link_but_is_not_listed(anon_api, leaky):
    slug = leaky.company.slug
    leaky.job.visibility = "link_only"
    leaky.job.save(update_fields=["visibility"])
    listed = anon_api.get(f"/api/v1/public/companies/{slug}/jobs").json()["results"]
    assert str(leaky.job.pk) not in [r["id"] for r in listed]
    opened = anon_api.get(f"/api/v1/public/companies/{slug}/jobs/{leaky.job.slug}")
    assert opened.status_code == 200


def test_the_offer_section_and_its_answers_of_a_released_letter_leak_nothing(anon_api, leaky):
    """U27: the status page carries the offer section; the section, the letter and the accept answer
    show no staff name, no salary and no internal key."""
    from apps.candidates import access

    app = leaky.application
    anon_api.cookies[access.DEVICE_COOKIE] = access.issue_device(app.candidate.email_hash)
    base = f"/api/v1/public/applications/{status_token(leaky)}"
    page = anon_api.get(base)
    assert page.status_code == 200, page.content[:200]
    assert "offer" in page.json()["sections"], "the offer section is on the status page"
    section = anon_api.get(f"{base}/offer")
    assert section.status_code == 200
    pdf = anon_api.get(f"{base}/offer/pdf")
    assert pdf.status_code == 200
    accepted = anon_api.post(
        f"{base}/offer/accept",
        {"accept": True, "fullName": app.candidate.full_name},
        format="json",
    )
    assert accepted.status_code == 200, accepted.content[:200]
    for resp in (page, section, accepted):
        assert_no_internal_fields(resp.json())
        text = resp.content.decode("utf-8", "replace")
        for marker in MARKERS:
            assert marker not in text, f"{marker} leaked by the offer section"
        assert leaky.hiring_manager.full_name not in text
