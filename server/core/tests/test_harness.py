"""Self-tests of ``core.testing``: each fixture and assertion helper proves it works (and fails)."""

import datetime as dt

import pytest
from django.urls import path
from django.utils import timezone
from rest_framework.response import Response

from core.errors import DomainError, StateNotAllowed
from core.models import Event, OutboundMessage
from core.testing import asserts
from core.testing.clients import IdempotentAPIClient
from core.tests.models import Widget
from core.views import CompanyAPIView


class Open(CompanyAPIView):
    def get(self, request, company):
        return Response({"ok": True, "email": request.user.email})

    def post(self, request, company):
        return Response({"key": request.headers.get("Idempotency-Key")}, status=201)


urlpatterns = [path("api/v1/c/<slug:company>/open", Open.as_view())]
pytestmark = [pytest.mark.django_db, pytest.mark.urls(__name__)]


# --- fixtures -----------------------------------------------------------------------------------------------


def test_company_fixtures(company, other_company, department):
    assert (company.code, company.slug, company.allowed_email_domains) == (
        "VDTC",
        "vdtc",
        ["vdtc.co.in"],
    )
    assert (other_company.code, other_company.slug) == ("VITE", "vite")
    assert (
        company.setup_complete and department.company_id == company.id and department.code == "AUD"
    )


def test_role_fixtures_have_the_right_membership(
    hr_admin,
    recruiter,
    hiring_manager,
    panel_user,
    outsider,
    tech_admin,
    company,
    other_company,
    department,
):
    def roles(user, comp):
        return list(user.memberships.filter(company=comp).values_list("roles", flat=True))

    assert roles(hr_admin, company) == [["hr_admin"]] and roles(recruiter, company) == [
        ["recruiter"]
    ]
    assert roles(hiring_manager, company) == [["hiring_manager"]] and roles(
        panel_user, company
    ) == [["panel_member"]]
    assert list(hiring_manager.memberships.get().departments.all()) == [department]
    assert (
        roles(outsider, other_company) == [["hr_admin"]]
        and not outsider.memberships.filter(company=company).exists()
    )
    assert tech_admin.is_technical_admin and not tech_admin.memberships.exists()


def test_make_user(make_user, company, other_company, department):
    first = make_user(company=company, roles=["recruiter", "hr_admin"], departments=[department])
    second = make_user(company=other_company, roles=["recruiter"])
    assert first.email != second.email and first.employee_id != second.employee_id
    membership = first.memberships.get()
    assert membership.roles == ["hr_admin", "recruiter"] and membership.is_default is True
    assert first.check_password("Test-Password-123!")
    assert make_user("exact@example.test").email == "exact@example.test"
    assert not make_user().memberships.exists()


def test_api_client_has_a_real_token_session_and_auto_idempotency_key(api, hr_admin, company):
    client = api(hr_admin)
    assert client.session_obj.user_id == hr_admin.id and client.user == hr_admin
    assert client.get(f"/api/v1/c/{company.slug}/open").json()["email"] == hr_admin.email
    key = client.post(f"/api/v1/c/{company.slug}/open", {}).json()["key"]
    assert key and key != client.post(f"/api/v1/c/{company.slug}/open", {}).json()["key"]
    assert (
        client.post(f"/api/v1/c/{company.slug}/open", {}, HTTP_IDEMPOTENCY_KEY="mine-12345").json()[
            "key"
        ]
        == "mine-12345"
    )
    client.auto_key = False
    asserts.assert_problem(
        client.post(f"/api/v1/c/{company.slug}/open", {}), 400, "IDEMPOTENCY_KEY_REQUIRED"
    )


def test_anon_api_is_unauthenticated(anon_api, company):
    assert isinstance(anon_api, IdempotentAPIClient)
    asserts.assert_problem(anon_api.get(f"/api/v1/c/{company.slug}/open"), 401, "NOT_AUTHENTICATED")


def test_ctx_for(ctx_for, hr_admin, tech_admin, company):
    ctx = ctx_for(hr_admin, company)
    assert ctx.has("masters.manage") and ctx.roles == {"hr_admin"} and ctx.actor == hr_admin
    assert ctx_for(tech_admin, company).is_technical_admin


def test_mail_outbox_is_a_live_view(mail_outbox, company):
    from core.messaging import send_email

    assert len(mail_outbox) == 0 and mail_outbox.last is None
    row = send_email(
        company_id=company.id,
        email_type="rejection",
        to=["a@example.org"],
        context={"candidate_name": "A", "job_title": "J"},
    )
    assert (
        list(mail_outbox) == [row] == mail_outbox.all()
        and mail_outbox[0] == row
        and mail_outbox.last == row
    )
    assert mail_outbox.for_type("rejection") == [row] and mail_outbox.for_type("otp_code") == []
    assert isinstance(row, OutboundMessage)


def test_on_commit_runs_callbacks(on_commit):
    from django.db import transaction

    calls = []
    with on_commit():
        transaction.on_commit(lambda: calls.append(1))
        assert calls == []
    assert calls == [1]


def test_freeze_ist(freeze_ist):
    moment = freeze_ist("30-11-2026 10:00")
    assert timezone.now() == moment == dt.datetime(2026, 11, 30, 4, 30, tzinfo=dt.UTC)
    freeze_ist("01-04-2027 00:00")
    assert timezone.now() == dt.datetime(2027, 3, 31, 18, 30, tzinfo=dt.UTC)


# --- assertion helpers: each passes when it should and fails when it should ---------------------------------


def fails(fn, *args, **kwargs):
    with pytest.raises(AssertionError):
        fn(*args, **kwargs)


def test_assert_problem(api, hr_admin, company, anon_api):
    resp = anon_api.get(f"/api/v1/c/{company.slug}/open")
    assert asserts.assert_problem(resp, 401, "NOT_AUTHENTICATED")["traceId"]
    fails(asserts.assert_problem, resp, 403, "NOT_AUTHENTICATED")
    fails(asserts.assert_problem, resp, 401, "TOKEN_INVALID")
    fails(asserts.assert_problem, api(hr_admin).get(f"/api/v1/c/{company.slug}/open"), 200, "X")


def test_assert_runs_twice():
    state = {"n": 0}

    def once_only():
        state["n"] += 1
        if state["n"] > 1:
            raise StateNotAllowed("again", code="ALREADY_DONE")
        Widget.objects.count()

    assert asserts.assert_runs_twice(once_only, code="ALREADY_DONE") is None
    fails_state = {"n": 0}

    def always_ok():
        fails_state["n"] += 1

    with pytest.raises(pytest.fail.Exception):
        asserts.assert_runs_twice(always_ok, code="ALREADY_DONE")  # second run must raise

    def wrong_code():
        raise DomainError("x", code="OTHER")

    with pytest.raises(DomainError):
        asserts.assert_runs_twice(wrong_code, code="ALREADY_DONE")


def test_assert_runs_twice_catches_a_second_row(company):
    state = {"n": 0}

    def creates_then_raises_after_adding_a_row():
        state["n"] += 1
        if state["n"] > 1:
            Widget.objects.create(company=company, name="extra")
            raise StateNotAllowed("again", code="ALREADY_DONE")

    fails(
        asserts.assert_runs_twice,
        creates_then_raises_after_adding_a_row,
        code="ALREADY_DONE",
        model=Widget,
    )


def test_assert_event(company):
    from core.events import record_event

    record_event(event_type="tests.thing.made", company=company, subject=company)
    asserts.assert_event("tests.thing.made")
    asserts.assert_event("tests.thing.made", subject=company)
    asserts.assert_event("tests.thing.other", count=0)
    fails(asserts.assert_event, "tests.thing.made", count=2)
    fails(asserts.assert_event, "tests.thing.other")
    assert Event.objects.count() == 1


def test_assert_other_company_denied(api, hr_admin, outsider, company):
    url = f"/api/v1/c/{company.slug}/open"
    asserts.assert_other_company_denied(api(outsider), "get", url)
    fails(asserts.assert_other_company_denied, api(hr_admin), "get", url)  # a member is not denied


def test_assert_permission_matrix(hr_admin, recruiter, outsider, tech_admin, company):
    url = f"/api/v1/c/{company.slug}/open"
    asserts.assert_permission_matrix(
        url, "get", allowed=[hr_admin, recruiter, tech_admin], denied=[outsider]
    )
    fails(asserts.assert_permission_matrix, url, "get", allowed=[outsider], denied=[])
    fails(asserts.assert_permission_matrix, url, "get", allowed=[], denied=[hr_admin])
    asserts.assert_permission_matrix(
        url, "post", allowed=[hr_admin], denied=[outsider], data_factory=lambda user: {}
    )


def test_assert_no_internal_fields(make_user):
    staff = make_user("hm@vdtc.co.in")
    asserts.assert_no_internal_fields(
        {
            "application": {"number": "X-1", "jobTitle": "A", "status": "Under review"},
            "timeline": [{"label": "Received"}],
        }
    )
    for bad in (
        "score",
        "maxMarks",
        "answer_key",
        "KnockoutFlags",
        "negotiatedSalary",
        "hiring_manager",
        "email_hash",
        "statusTokenHash",
        "ip",
        "user_agent",
        "internal",
        "createdBy",
        "decision",
    ):
        fails(asserts.assert_no_internal_fields, {"a": [{"b": {bad: 1}}]})
    fails(asserts.assert_no_internal_fields, {"contact": staff.email})
    fails(asserts.assert_no_internal_fields, {"note": "ok", "x": [staff.email.upper()]})
    fails(asserts.assert_no_internal_fields, {"custom": 1}, extra=["Custom"])
    asserts.assert_no_internal_fields({"custom": 1})
    assert "stage" in asserts.INTERNAL_FIELDS and "subStage".lower() in asserts.INTERNAL_FIELDS


def test_assert_masked_helpers():
    asserts.assert_masked_email("ra****@gmail.com")
    asserts.assert_masked_phone("+91 ••••• 43210")
    for bad in ("ravi@gmail.com", "ra***@gmail.com", ""):
        fails(asserts.assert_masked_email, bad)
    for bad in ("+919876543210", "+91 98765 43210", ""):
        fails(asserts.assert_masked_phone, bad)
