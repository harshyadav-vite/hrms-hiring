"""C3: bootstrap command, dormancy job, last-technical-admin guard, new-device email."""

import datetime as dt
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from apps.accounts.models import AuthSession, User
from apps.accounts.services import users as user_service
from apps.accounts.tasks import deactivate_dormant
from core.errors import Conflict
from core.models import Event, JobRun
from core.testing.asserts import assert_event, assert_problem
from core.testing.clients import anonymous_client

from .helpers import ME, PASSWORD, bearer, login

pytestmark = pytest.mark.django_db

INITIAL = "Bootstrap-Initial-Pass-42"


@pytest.fixture
def ta_env(settings):
    settings.TECHNICAL_ADMIN_EMAIL = "Tech@Vite.co.in"
    settings.TECHNICAL_ADMIN_NAME = "Technical Admin"
    settings.TECHNICAL_ADMIN_INITIAL_PASSWORD = INITIAL
    return settings


def run_bootstrap() -> str:
    out = StringIO()
    call_command("bootstrap_technical_admin", stdout=out)
    return out.getvalue()


# --- bootstrap ---


def test_bootstrap_creates_the_technical_admin_once_runs_twice(ta_env):
    first = run_bootstrap()
    second = run_bootstrap()  # runs twice: still one user
    assert User.objects.filter(email="tech@vite.co.in").count() == 1
    user = User.objects.get(email="tech@vite.co.in")
    assert user.is_technical_admin and user.must_change_password
    assert user.employee_id == "TA-0001" and user.full_name == "Technical Admin"
    assert user.check_password(INITIAL)
    assert "Created" in first and "already exists" in second  # an active admin is there now
    assert INITIAL not in first + second  # the password is never printed
    assert_event("accounts.user.created", count=1)
    assert INITIAL not in str(Event.objects.get(event_type="accounts.user.created").payload)


def test_bootstrap_never_overwrites_a_changed_password(ta_env):
    run_bootstrap()
    user = User.objects.get(email="tech@vite.co.in")
    user.set_password("My-Own-Changed-Passphrase-1")
    user.must_change_password = False
    user.save()
    run_bootstrap()
    user.refresh_from_db()
    assert user.check_password("My-Own-Changed-Passphrase-1") and not user.must_change_password


def test_bootstrap_picks_a_free_employee_id(ta_env, make_user):
    make_user("someone@vite.co.in").__class__.objects.filter(email="someone@vite.co.in").update(
        employee_id="TA-0001"
    )
    run_bootstrap()
    assert User.objects.get(email="tech@vite.co.in").employee_id == "TA-0002"


def test_bootstrap_needs_a_password_that_meets_the_policy(ta_env):
    ta_env.TECHNICAL_ADMIN_INITIAL_PASSWORD = ""
    with pytest.raises(CommandError, match="INITIAL_PASSWORD"):
        run_bootstrap()
    ta_env.TECHNICAL_ADMIN_INITIAL_PASSWORD = "short"
    with pytest.raises(CommandError, match="not allowed"):
        run_bootstrap()
    assert not User.objects.filter(email="tech@vite.co.in").exists()


def test_bootstrapped_admin_must_change_password_before_anything_else(ta_env, anon_api):
    run_bootstrap()
    resp = anon_api.post(
        "/api/v1/auth/login", {"email": "tech@vite.co.in", "password": INITIAL}, format="json"
    )
    assert resp.status_code == 200 and resp.json()["mustChangePassword"] is True
    client = bearer(anonymous_client(), resp.json()["accessToken"])
    assert_problem(
        client.get("/api/v1/notifications/unread-count"), 403, "PASSWORD_CHANGE_REQUIRED"
    )
    assert client.get(ME).status_code == 200


# --- last technical admin ---


def test_deactivating_the_last_technical_admin_is_refused(make_user, tech_admin):
    actor = make_user(is_technical_admin=True)
    user_service.deactivate_user(actor, reason="left", actor=tech_admin)  # one of two: fine
    with pytest.raises(Conflict) as caught:
        user_service.deactivate_user(tech_admin, reason="left", actor=None)
    assert caught.value.code == "LAST_TECHNICAL_ADMIN" and caught.value.http_status == 409
    tech_admin.refresh_from_db()
    assert tech_admin.is_active


def test_cannot_deactivate_yourself(tech_admin, make_user):
    make_user(is_technical_admin=True)
    from core.errors import StateNotAllowed

    with pytest.raises(StateNotAllowed):
        user_service.deactivate_user(tech_admin, reason="oops", actor=tech_admin)


# --- dormancy ---


def age(user, days, *, login=True):
    moment = timezone.now() - dt.timedelta(days=days)
    User.objects.filter(pk=user.pk).update(
        created_at=moment - dt.timedelta(days=1), last_login_at=moment if login else None
    )


def test_dormant_users_are_deactivated_but_technical_admins_and_active_ones_are_not(
    make_user, company, tech_admin, api
):
    dormant = make_user(company=company, roles=["recruiter"])
    active = make_user(company=company, roles=["recruiter"])
    never = make_user(company=company, roles=["recruiter"])
    reactivated = make_user(company=company, roles=["recruiter"])
    age(dormant, 91)
    age(active, 89)
    age(never, 91, login=False)
    age(reactivated, 200)
    User.objects.filter(pk=reactivated.pk).update(reactivated_at=timezone.now())
    age(tech_admin, 400)
    client = api(dormant)
    AuthSession.objects.filter(user=dormant).update(last_seen_at=timezone.now())
    version = User.objects.get(pk=dormant.pk).auth_version

    result = deactivate_dormant()

    assert result == {"checked": 2, "deactivated": 2}
    for user, expect_active in (
        (dormant, False),
        (never, False),
        (active, True),
        (reactivated, True),
        (tech_admin, True),
    ):
        user.refresh_from_db()
        assert user.is_active is expect_active, user.email
    dormant.refresh_from_db()
    assert dormant.auth_version == version + 1 and dormant.deactivation_reason
    assert not AuthSession.objects.filter(user=dormant, revoked_at__isnull=True).exists()
    assert_problem(client.get(ME), 401, "SESSION_REVOKED")
    assert Event.objects.filter(event_type="accounts.user.deactivated").count() == 2
    event = Event.objects.filter(
        event_type="accounts.user.deactivated", subject_id=dormant.pk
    ).get()
    assert event.source == "celery" and event.actor_id is None
    run = JobRun.objects.get(name="accounts.deactivate_dormant")
    assert run.state == "ok" and run.counts == {"checked": 2, "deactivated": 2}


def test_dormancy_job_runs_twice_without_changing_anything_more(make_user, company):
    user = make_user(company=company, roles=["recruiter"])
    age(user, 120)
    assert deactivate_dormant()["deactivated"] == 1
    assert deactivate_dormant() == {"checked": 0, "deactivated": 0}
    assert Event.objects.filter(event_type="accounts.user.deactivated").count() == 1
    assert JobRun.objects.filter(name="accounts.deactivate_dormant").count() == 2


def test_dormancy_is_scheduled_daily_at_three_ist():
    from apps.accounts.schedules import SCHEDULES

    (schedule,) = SCHEDULES
    assert schedule.task == "accounts.deactivate_dormant" and schedule.crontab == "0 3 * * *"


# --- new-device email ---

CHROME_WIN = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0 Safari/537.36"
FIREFOX_MAC = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14.0) Gecko/20100101 Firefox/121.0"


def test_first_login_from_a_device_sends_one_email_and_the_same_device_does_not(
    anon_api, hr_admin, mail_outbox
):
    login(anon_api, hr_admin, HTTP_USER_AGENT=CHROME_WIN, REMOTE_ADDR="10.5.5.10")
    assert len(mail_outbox.for_type("staff_new_device")) == 1
    message = mail_outbox.for_type("staff_new_device")[0]
    assert message.to == [hr_admin.email] and "10.5.5.10" in message.body_html
    assert message.recipient_user_id == hr_admin.id
    # second login, same browser family and same /24: no email
    login(anon_api, hr_admin, HTTP_USER_AGENT=CHROME_WIN + " ", REMOTE_ADDR="10.5.5.77")
    assert len(mail_outbox.for_type("staff_new_device")) == 1
    assert Event.objects.filter(event_type="auth.login", payload__new_device=True).count() == 1


def test_new_browser_or_new_network_sends_a_new_email(anon_api, hr_admin, mail_outbox):
    login(anon_api, hr_admin, HTTP_USER_AGENT=CHROME_WIN, REMOTE_ADDR="10.5.5.10")
    login(anon_api, hr_admin, HTTP_USER_AGENT=FIREFOX_MAC, REMOTE_ADDR="10.5.5.10")
    login(anon_api, hr_admin, HTTP_USER_AGENT=CHROME_WIN, REMOTE_ADDR="10.6.6.10")
    assert len(mail_outbox.for_type("staff_new_device")) == 3
    login(anon_api, hr_admin, HTTP_USER_AGENT=FIREFOX_MAC, REMOTE_ADDR="10.5.5.200")
    assert len(mail_outbox.for_type("staff_new_device")) == 3


def test_email_leaves_from_the_users_default_company(
    anon_api, make_user, company, other_company, mail_outbox
):
    from apps.accounts.models import CompanyMembership

    user = make_user(company=company, roles=["recruiter"])
    CompanyMembership.objects.filter(user=user).update(is_default=False)
    CompanyMembership.objects.create(
        user=user, company=other_company, roles=["recruiter"], is_default=True
    )
    login(anon_api, user)
    assert mail_outbox.for_type("staff_new_device")[0].company_id == other_company.id


def test_a_mail_problem_never_blocks_sign_in(anon_api, hr_admin, monkeypatch):
    def boom(**kwargs):
        raise RuntimeError("mail system down")

    monkeypatch.setattr("apps.accounts.services.devices.send_email", boom)
    resp = login(anon_api, hr_admin)
    assert resp.status_code == 200 and AuthSession.objects.filter(user=hr_admin).count() == 1


def test_technical_admin_without_a_membership_still_gets_the_email(
    anon_api, tech_admin, company, mail_outbox
):
    login(anon_api, tech_admin)
    assert mail_outbox.for_type("staff_new_device")[0].company_id == company.id


def test_user_agent_and_ip_are_escaped_in_the_email(anon_api, hr_admin, mail_outbox):
    login(anon_api, hr_admin, HTTP_USER_AGENT="<script>alert(1)</script>")
    assert "<script>" not in mail_outbox.for_type("staff_new_device")[0].body_html
    assert PASSWORD not in mail_outbox.for_type("staff_new_device")[0].body_html
