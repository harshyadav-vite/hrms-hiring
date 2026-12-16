"""U20 C3: the candidate status page (CONTRACTS 8.2): device check, timeline, section host, withdraw,
the OTP reopen, and that nothing internal or secret leaks."""

from __future__ import annotations

import datetime as dt

import pytest
from django.utils import timezone

from apps.applications.factories import ApplicationFactory, NoteFactory, StageMoveFactory
from apps.applications.models import Application, StageMove
from apps.candidates import access
from apps.candidates.factories import CandidateFactory
from apps.candidates.status_links import status_link_for
from apps.candidates.tests.apply_env import EMAIL, apply_once, candidate_browser
from core.models import Event
from core.normalize import email_hash
from core.registries import status_sections
from core.testing.asserts import assert_no_internal_fields, assert_problem
from core.testing.clients import anonymous_client

pytestmark = pytest.mark.django_db
BASE = "/api/v1/public/applications"


def token_for(application) -> str:
    return status_link_for(application).rsplit("/status/", 1)[1]


def trusted(application):
    """A browser that already passed the code for the application's candidate."""
    client = anonymous_client()
    client.cookies[access.DEVICE_COOKIE] = access.issue_device(application.candidate.email_hash)
    return client


@pytest.fixture
def application(job):
    candidate = CandidateFactory(email=EMAIL, email_hash=email_hash(EMAIL), full_name="Ravi Kumar")
    return ApplicationFactory(job_post=job, candidate=candidate, stage="applied")


@pytest.fixture
def clean_sections():
    """A test registers its own providers and leaves the registry as it found it."""
    saved = dict(status_sections._items)
    yield status_sections
    status_sections._items.clear()
    status_sections._items.update(saved)


# --- access ------------------------------------------------------------------------------------


def test_an_unknown_wrong_or_empty_token_is_404_with_one_body(application):
    client = trusted(application)
    bodies = []
    for token in ("a" * 40, "short", token_for(application)[:-3] + "xyz"):
        resp = client.get(f"{BASE}/{token}")
        assert_problem(resp, 404, "NOT_FOUND")
        body = resp.json()
        body.pop("traceId")
        bodies.append(body)
    assert bodies[0] == bodies[1] == bodies[2]


def test_a_valid_token_on_a_new_device_needs_the_code_and_says_where_it_went(application):
    token = token_for(application)
    resp = anonymous_client().get(f"{BASE}/{token}")
    body = assert_problem(resp, 401, "OTP_REQUIRED")
    assert body["maskedEmail"] == "ra*********@example.test" or body["maskedEmail"].endswith(
        "@example.test"
    )
    assert EMAIL not in resp.content.decode() and "ravi.kumar" not in resp.content.decode()
    # a cookie issued for somebody else is no use either
    other = anonymous_client()
    other.cookies[access.DEVICE_COOKIE] = access.issue_device(email_hash("other@example.test"))
    assert_problem(other.get(f"{BASE}/{token}"), 401, "OTP_REQUIRED")


def test_the_reopen_flow_on_a_new_device_sets_the_cookie(application, sent_code, mail_outbox):
    token = token_for(application)
    client = anonymous_client()
    sent = client.post(f"{BASE}/{token}/otp/send", {}, format="json")
    assert sent.status_code == 200 and sent.json()["sent"] is True
    assert "maskedEmail" in sent.json() and EMAIL not in sent.content.decode()
    assert mail_outbox.for_type("otp_code")[0].to == [EMAIL]  # the address on file, never typed

    wrong = client.post(f"{BASE}/{token}/otp/verify", {"code": "000000"}, format="json")
    assert_problem(wrong, 400, "OTP_INVALID")

    ok = client.post(f"{BASE}/{token}/otp/verify", {"code": sent_code()}, format="json")
    assert ok.status_code == 200 and ok.json()["verified"] is True
    assert access.DEVICE_COOKIE in ok.cookies and access.DEVICE_COOKIE not in ok.content.decode()
    assert client.get(f"{BASE}/{token}").status_code == 200  # the cookie now travels with it

    again = client.post(f"{BASE}/{token}/otp/send", {}, format="json")
    assert again.json() == {"trusted": True}  # a trusted browser gets no second code


def test_the_reopen_endpoints_do_not_reveal_whether_a_token_exists(application):
    client = anonymous_client()
    assert_problem(client.post(f"{BASE}/{'b' * 40}/otp/send", {}, format="json"), 404, "NOT_FOUND")
    assert_problem(
        client.post(f"{BASE}/{'b' * 40}/otp/verify", {"code": "123456"}, format="json"),
        404,
        "NOT_FOUND",
    )


def test_a_blacklisted_contact_gets_no_code_on_reopen(application, mail_outbox):
    from apps.blacklist.factories import BlacklistEntryFactory

    BlacklistEntryFactory(email=EMAIL)
    resp = anonymous_client().post(f"{BASE}/{token_for(application)}/otp/send", {}, format="json")
    assert_problem(resp, 403, "APPLICATION_REFUSED")
    assert not mail_outbox.for_type("otp_code")


def test_wrong_status_links_are_rate_limited_per_address(application, monkeypatch):
    from apps.candidates import status_views

    monkeypatch.setattr(status_views, "MISSES_PER_IP_PER_HOUR", 3)
    client = anonymous_client()
    codes = [client.get(f"{BASE}/{'c' * 40}").status_code for _ in range(5)]
    assert codes[:3] == [404, 404, 404] and codes[3] == 429


def test_the_response_is_never_cached(application):
    resp = trusted(application).get(f"{BASE}/{token_for(application)}")
    assert resp.status_code == 200 and "no-store" in resp["Cache-Control"]


def test_the_access_log_line_shows_the_placeholder_not_the_token(application):
    from structlog.testing import capture_logs

    token = token_for(application)
    from core.logging import sanitize_path

    assert sanitize_path(f"/api/v1/public/applications/{token}") == (
        "/api/v1/public/applications/<token>"
    )
    assert sanitize_path(f"/api/v1/public/applications/{token}/withdraw") == (
        "/api/v1/public/applications/<token>/withdraw"
    )
    with capture_logs() as logs:
        trusted(application).get(f"{BASE}/{token}")
    assert token not in str(logs)


# --- the payload -------------------------------------------------------------------------------


def test_the_payload_is_exactly_the_documented_shape_and_nothing_internal(
    application, full_pipeline
):
    pipeline = full_pipeline("interview")
    populated = pipeline.application
    populated.knockout_flags = [{"questionId": "q1", "label": "Notice period"}]
    populated.save(update_fields=["knockout_flags"])
    NoteFactory(application=populated, body="Weak on audit basics")
    for tag in ("Strong", "Callback"):
        from apps.applications.factories import TagFactory
        from apps.applications.models import ApplicationTag

        ApplicationTag.objects.create(
            application=populated, tag=TagFactory(company=populated.company, name=tag)
        )
    resp = trusted(populated).get(f"{BASE}/{token_for(populated)}")
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert set(body) == {"application", "timeline", "sections", "reasonOptions", "branding"}
    assert set(body["application"]) == {
        "number",
        "jobTitle",
        "companyName",
        "companySlug",
        "submittedAt",
        "status",
        "canWithdraw",
        "isClosed",
    }
    assert body["application"]["status"] == "Interview"
    assert body["application"]["canWithdraw"] is True and body["application"]["isClosed"] is False
    assert set(body["branding"]) == {"primary", "accent", "headingFont", "bodyFont", "logoUrl"}
    assert_no_internal_fields(body)
    text = resp.content.decode().lower()
    for hidden in (
        "weak on audit",
        "knockout",
        "notice period",
        "strong",
        "callback",
        "shortlisted",
    ):
        assert hidden not in text
    assert "stage" not in {k.lower() for k in body["application"]}


def test_closed_states_show_only_the_outcome(full_pipeline):
    for stage, label in (
        ("hired", "Hired"),
        ("rejected", "Not selected"),
        ("withdrawn", "Withdrawn"),
    ):
        pipeline = full_pipeline(stage)
        body = trusted(pipeline.application).get(f"{BASE}/{token_for(pipeline.application)}").json()
        assert body["application"]["status"] == label
        assert (
            body["application"]["canWithdraw"] is False and body["application"]["isClosed"] is True
        )


def test_the_timeline_uses_candidate_labels_with_dates_and_shows_under_review_once(application):
    base = timezone.now() - dt.timedelta(days=5)
    steps = [("", "applied", 0), ("applied", "screening", 1), ("screening", "shortlisted", 2)]
    for a, b, day in steps:
        StageMoveFactory(
            application=application,
            from_stage=a,
            to_stage=b,
            source="manual",
            created_at=base + dt.timedelta(days=day),
        )
    body = trusted(application).get(f"{BASE}/{token_for(application)}").json()
    labels = [row["label"] for row in body["timeline"]]
    assert labels == ["Received", "Under review"]
    assert all(set(row) == {"label", "at"} and row["at"] for row in body["timeline"])


# --- the section host --------------------------------------------------------------------------


def test_sections_come_in_order_and_a_none_provider_is_left_out(application, clean_sections):
    clean_sections.register("later", lambda app: {"x": 2}, order=50)
    clean_sections.register("first", lambda app: {"x": 1}, order=5)
    clean_sections.register("nothing", lambda app: None, order=10)
    body = trusted(application).get(f"{BASE}/{token_for(application)}").json()
    assert list(body["sections"]) == ["first", "later"]
    assert body["sections"]["first"] == {"x": 1}


def test_a_failing_provider_is_logged_and_omitted_not_fatal(application, clean_sections):
    from structlog.testing import capture_logs

    def boom(app):
        raise RuntimeError("provider broke")

    clean_sections.register("bad", boom, order=1)
    clean_sections.register("good", lambda app: {"ok": True}, order=2)
    with capture_logs() as logs:
        resp = trusted(application).get(f"{BASE}/{token_for(application)}")
    assert resp.status_code == 200 and list(resp.json()["sections"]) == ["good"]
    assert any(
        line["event"] == "status.section.failed" and line["section"] == "bad" for line in logs
    )


def test_a_provider_that_slips_an_internal_field_is_dropped(application, clean_sections):
    clean_sections.register("leaky", lambda app: {"rows": [{"decision": "yes"}]}, order=1)
    clean_sections.register("fine", lambda app: {"n": 1}, order=2)
    body = trusted(application).get(f"{BASE}/{token_for(application)}").json()
    assert list(body["sections"]) == ["fine"]


def test_a_database_error_in_one_provider_does_not_poison_the_page(application, clean_sections):
    from django.db import connection

    def sql_error(app):
        with connection.cursor() as cursor:
            cursor.execute("SELECT * FROM table_that_does_not_exist")

    clean_sections.register("sql", sql_error, order=1)
    clean_sections.register("after", lambda app: {"n": 1}, order=2)
    resp = trusted(application).get(f"{BASE}/{token_for(application)}")
    assert resp.status_code == 200 and list(resp.json()["sections"]) == ["after"]


# --- withdraw ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "stage", ["applied", "screening", "shortlisted", "interview", "documents", "offer"]
)
def test_withdraw_from_every_open_stage(full_pipeline, stage):
    pipeline = full_pipeline(stage)
    application = pipeline.application
    client = trusted(application)
    resp = client.post(
        f"{BASE}/{token_for(application)}/withdraw", {"reason": "Found another job"}, format="json"
    )
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert (
        body["application"]["status"] == "Withdrawn" and body["application"]["canWithdraw"] is False
    )
    assert_no_internal_fields(body)
    row = Application.objects.get(pk=application.pk)
    assert row.stage == "withdrawn" and row.withdrawn_at and row.is_open is False
    move = StageMove.objects.filter(application=row).order_by("-created_at").first()
    assert move.source == "candidate.withdraw" and move.reason == "Found another job"
    event = Event.objects.filter(
        event_type="applications.application.stage_changed", subject_id=row.pk
    ).latest("occurred_at")
    assert event.ip  # who and from where (G08 trail)


def test_withdraw_twice_is_409_and_hired_or_closed_cannot_withdraw(application, full_pipeline):
    client = trusted(application)
    url = f"{BASE}/{token_for(application)}/withdraw"
    assert client.post(url, {}, format="json").status_code == 200
    again = client.post(url, {}, format="json")
    assert_problem(again, 409, "ALREADY_IN_STAGE")
    assert "withdrawn" in again.json()["detail"].lower()
    for stage in ("hired", "rejected", "offer_declined"):
        closed = full_pipeline(stage).application
        resp = trusted(closed).post(f"{BASE}/{token_for(closed)}/withdraw", {}, format="json")
        assert_problem(resp, 409, "STATE_NOT_ALLOWED")
        assert "stage" not in resp.json()["detail"].lower()
        assert Application.objects.get(pk=closed.pk).stage == stage


def test_withdraw_needs_a_trusted_device_and_a_repeat_moves_nothing_twice(application):
    token = token_for(application)
    assert_problem(
        anonymous_client().post(f"{BASE}/{token}/withdraw", {}, format="json"), 401, "OTP_REQUIRED"
    )
    assert Application.objects.get(pk=application.pk).stage == "applied"
    client = trusted(application)
    first = client.post(
        f"{BASE}/{token}/withdraw", {}, format="json", HTTP_IDEMPOTENCY_KEY="wd-key-0001"
    )
    repeat = client.post(
        f"{BASE}/{token}/withdraw", {}, format="json", HTTP_IDEMPOTENCY_KEY="wd-key-0001"
    )
    assert first.status_code == 200
    assert_problem(repeat, 409, "ALREADY_IN_STAGE")
    assert StageMove.objects.filter(application=application, to_stage="withdrawn").count() == 1


def test_no_idempotency_record_holds_the_status_token(job, mail_outbox):
    """The apply answer carries no link, and the one write whose path holds the token (withdraw)
    is outside the 24-hour key store, so the raw token is never kept there."""
    from core.models import IdempotencyRecord

    client = candidate_browser(job)
    resp = apply_once(client, job)
    assert resp.status_code == 201
    application = Application.objects.get()
    token = token_for(application)
    trusted(application).post(f"{BASE}/{token}/withdraw", {}, format="json")
    anonymous_client().post(f"{BASE}/{token}/otp/send", {}, format="json")
    assert IdempotencyRecord.objects.exists()  # the apply and upload calls are stored
    for record in IdempotencyRecord.objects.all():
        assert token not in (record.path or "") and token not in (record.response_body or "")


def test_a_long_or_multiline_reason_is_bounded_and_flattened(application):
    client = trusted(application)
    url = f"{BASE}/{token_for(application)}/withdraw"
    too_long = client.post(url, {"reason": "x" * 501}, format="json")
    assert_problem(too_long, 400, "VALIDATION_ERROR")
    ok = client.post(url, {"reason": "line one\n\n  line two"}, format="json")
    assert ok.status_code == 200
    move = StageMove.objects.filter(application=application, to_stage="withdrawn").get()
    assert move.reason == "line one line two"


# --- the whole journey and the secrets ---------------------------------------------------------


def test_apply_then_open_the_status_page_from_the_emailed_link(job, mail_outbox):
    client = candidate_browser(job)
    resp = apply_once(client, job)
    assert resp.status_code == 201
    application = Application.objects.get()
    body = trusted(application).get(f"{BASE}/{token_for(application)}").json()
    assert body["application"]["number"] == resp.json()["number"]
    assert body["application"]["status"] == "Received"
    assert [row["label"] for row in body["timeline"]] == ["Received"]


def test_the_status_token_is_stored_hashed_and_encrypted_only(application):
    from django.db import connection

    token = token_for(application)
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT status_token_hash, status_token_enc FROM applications_application WHERE id=%s",
            [application.pk],
        )
        hashed, enc = cursor.fetchone()
    assert token not in hashed and token.encode() not in bytes(enc)
    assert not any(token in str(e.payload) for e in Event.objects.all())


def test_the_section_filter_covers_every_internal_field_the_test_helper_knows():
    from apps.candidates.public_status import INTERNAL_FIELDS
    from core.testing.asserts import INTERNAL_FIELDS as KNOWN

    assert KNOWN <= INTERNAL_FIELDS
