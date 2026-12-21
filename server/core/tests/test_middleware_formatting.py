import datetime as dt
from decimal import Decimal

import pytest
from django.core.cache import cache
from django.template import Context, Engine
from django.urls import path
from rest_framework.response import Response

from core import formatting as f
from core.base_models import check_unchanged
from core.errors import StaleWrite
from core.middleware import clear_public_origins_cache, origin_of
from core.testing.asserts import assert_problem
from core.views import GlobalAPIView, PublicAPIView


class Ping(GlobalAPIView):
    def get(self, request):
        return Response({"ok": True})

    def post(self, request):
        return Response({"ok": True})


class PublicPing(PublicAPIView):
    def get(self, request):
        return Response({"ok": True})

    def post(self, request):
        return Response({"ok": True})


urlpatterns = [
    path("api/v1/ping", Ping.as_view()),
    path("api/v1/public/ping", PublicPing.as_view()),
]
pytestmark = [pytest.mark.django_db, pytest.mark.urls(__name__)]


@pytest.fixture(autouse=True)
def _origins(settings):
    settings.PUBLIC_URL = "https://hrms.vdtc.co.in"
    settings.CORS_ALLOWED_ORIGINS = ["https://hrms.vdtc.co.in"]

    cache.clear()
    clear_public_origins_cache()


# --- CORS ------------------------------------------------------------------------------------------------


def test_public_get_allows_a_configured_company_origin_without_credentials(anon_api, company):
    resp = anon_api.get("/api/v1/public/ping", HTTP_ORIGIN="https://vdtc.co.in")
    assert resp["Access-Control-Allow-Origin"] == "https://vdtc.co.in"
    assert "Access-Control-Allow-Credentials" not in resp
    assert "origin" in resp["Vary"].lower()
    assert "X-Request-Id" in resp["Access-Control-Expose-Headers"]


def test_union_of_all_active_companies_origins(anon_api, company, other_company):
    for origin in ("https://www.vdtc.co.in", "https://vite.co.in"):
        assert (
            anon_api.get("/api/v1/public/ping", HTTP_ORIGIN=origin)["Access-Control-Allow-Origin"]
            == origin
        )


def test_unknown_origin_gets_no_cors_headers(anon_api, company):
    resp = anon_api.get("/api/v1/public/ping", HTTP_ORIGIN="https://evil.example")
    assert resp.status_code == 200 and "Access-Control-Allow-Origin" not in resp


def test_company_origin_is_refused_on_staff_paths(api, hr_admin, company):
    resp = api(hr_admin).get("/api/v1/ping", HTTP_ORIGIN="https://vdtc.co.in")
    assert resp.status_code == 200 and "Access-Control-Allow-Origin" not in resp


def test_the_app_origin_is_allowed_on_staff_paths_with_credentials(api, hr_admin):
    resp = api(hr_admin).get("/api/v1/ping", HTTP_ORIGIN="https://hrms.vdtc.co.in")
    assert resp["Access-Control-Allow-Origin"] == "https://hrms.vdtc.co.in"
    assert resp["Access-Control-Allow-Credentials"] == "true"


def test_inactive_company_origins_are_dropped_and_edits_apply_after_the_cache(anon_api, company):
    assert "Access-Control-Allow-Origin" in anon_api.get(
        "/api/v1/public/ping", HTTP_ORIGIN="https://vdtc.co.in"
    )
    company.allowed_origins = ["https://new.vdtc.co.in"]
    company.save()
    clear_public_origins_cache()  # the edit screen calls this; otherwise it applies within 30 s
    assert "Access-Control-Allow-Origin" not in anon_api.get(
        "/api/v1/public/ping", HTTP_ORIGIN="https://vdtc.co.in"
    )
    assert "Access-Control-Allow-Origin" in anon_api.get(
        "/api/v1/public/ping", HTTP_ORIGIN="https://new.vdtc.co.in"
    )
    company.status = "inactive"
    company.save()
    clear_public_origins_cache()
    assert "Access-Control-Allow-Origin" not in anon_api.get(
        "/api/v1/public/ping", HTTP_ORIGIN="https://new.vdtc.co.in"
    )


def test_preflight_lists_our_headers(anon_api, company):
    resp = anon_api.options(
        "/api/v1/public/ping",
        HTTP_ORIGIN="https://vdtc.co.in",
        HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST",
        HTTP_ACCESS_CONTROL_REQUEST_HEADERS="idempotency-key,x-apply-token",
    )
    assert resp.status_code == 200 and resp["Access-Control-Allow-Origin"] == "https://vdtc.co.in"
    allowed = resp["Access-Control-Allow-Headers"].lower()
    assert (
        "idempotency-key" in allowed and "x-apply-token" in allowed and "authorization" in allowed
    )
    assert (
        "POST" in resp["Access-Control-Allow-Methods"] and resp["Access-Control-Max-Age"] == "600"
    )


# --- CORS: public paths and credentials (AS-285, BUG-U59-02) ---------------------------------------------

DEV_SPA = "http://127.0.0.1:5173"


@pytest.fixture
def dev_split(settings):
    """The dev layout: the SPA and the API on different origins, the SPA listed in the env."""
    settings.CORS_ALLOWED_ORIGINS = ["https://hrms.vdtc.co.in", DEV_SPA]


def test_public_path_gives_the_apps_own_origin_credentials(anon_api, company):
    resp = anon_api.get("/api/v1/public/ping", HTTP_ORIGIN="https://hrms.vdtc.co.in")
    assert resp["Access-Control-Allow-Origin"] == "https://hrms.vdtc.co.in"
    assert resp["Access-Control-Allow-Credentials"] == "true"
    assert "origin" in resp["Vary"].lower()


def test_public_path_gives_the_configured_dev_origin_credentials(anon_api, company, dev_split):
    resp = anon_api.get("/api/v1/public/ping", HTTP_ORIGIN=DEV_SPA)
    assert resp["Access-Control-Allow-Origin"] == DEV_SPA
    assert resp["Access-Control-Allow-Credentials"] == "true"


def test_public_path_never_answers_a_wildcard_with_credentials(anon_api, company, dev_split):
    for origin in (DEV_SPA, "https://hrms.vdtc.co.in", "https://vdtc.co.in"):
        resp = anon_api.get("/api/v1/public/ping", HTTP_ORIGIN=origin)
        assert resp["Access-Control-Allow-Origin"] == origin != "*"


def test_public_path_refuses_a_foreign_origin_even_with_the_dev_origin_set(
    anon_api, company, dev_split
):
    for origin in ("https://evil.example", "http://127.0.0.1:5174", "http://localhost:5173", "null"):
        resp = anon_api.get("/api/v1/public/ping", HTTP_ORIGIN=origin)
        assert "Access-Control-Allow-Origin" not in resp, origin
        assert "Access-Control-Allow-Credentials" not in resp, origin


def test_a_company_site_still_gets_no_credentials_with_the_dev_origin_set(
    anon_api, company, dev_split
):
    resp = anon_api.get("/api/v1/public/ping", HTTP_ORIGIN="https://vdtc.co.in")
    assert resp["Access-Control-Allow-Origin"] == "https://vdtc.co.in"
    assert "Access-Control-Allow-Credentials" not in resp


def test_public_preflight_from_the_dev_origin_allows_credentials(anon_api, company, dev_split):
    resp = anon_api.options(
        "/api/v1/public/ping",
        HTTP_ORIGIN=DEV_SPA,
        HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST",
        HTTP_ACCESS_CONTROL_REQUEST_HEADERS="idempotency-key,content-type",
    )
    assert resp.status_code == 200
    assert resp["Access-Control-Allow-Origin"] == DEV_SPA
    assert resp["Access-Control-Allow-Credentials"] == "true"
    assert "idempotency-key" in resp["Access-Control-Allow-Headers"].lower()
    assert "POST" in resp["Access-Control-Allow-Methods"]


def test_public_preflight_from_a_foreign_origin_gets_nothing(anon_api, company, dev_split):
    resp = anon_api.options(
        "/api/v1/public/ping",
        HTTP_ORIGIN="https://evil.example",
        HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST",
    )
    assert "Access-Control-Allow-Origin" not in resp
    assert "Access-Control-Allow-Credentials" not in resp


def test_public_preflight_from_a_company_site_has_no_credentials(anon_api, company, dev_split):
    resp = anon_api.options(
        "/api/v1/public/ping",
        HTTP_ORIGIN="https://vdtc.co.in",
        HTTP_ACCESS_CONTROL_REQUEST_METHOD="GET",
    )
    assert resp["Access-Control-Allow-Origin"] == "https://vdtc.co.in"
    assert "Access-Control-Allow-Credentials" not in resp


def test_origin_normalisation():
    assert origin_of("HTTPS://Vdtc.co.in/careers?x=1") == "https://vdtc.co.in"
    assert origin_of("not a url") == "" and origin_of("") == ""


# --- browser origin guard ---------------------------------------------------------------------------------


@pytest.fixture
def guard(settings):
    settings.BROWSER_ORIGIN_GUARD = True
    settings.BROWSER_GUARD_BYPASS_SECRET = "bypass-secret-123"


def test_guard_is_off_by_default(api, hr_admin):
    assert (
        api(hr_admin).post("/api/v1/ping", {}, HTTP_SEC_FETCH_SITE="cross-site").status_code == 200
    )


def test_guard_rejects_a_cross_site_post(api, hr_admin, guard):
    resp = api(hr_admin).post(
        "/api/v1/ping", {}, HTTP_SEC_FETCH_SITE="cross-site", HTTP_ORIGIN="https://evil.example"
    )
    assert_problem(resp, 403, "ORIGIN_NOT_ALLOWED")


def test_guard_rejects_a_post_with_no_browser_headers(api, hr_admin, guard):
    assert_problem(api(hr_admin).post("/api/v1/ping", {}), 403, "ORIGIN_NOT_ALLOWED")


@pytest.mark.parametrize("site", ["same-origin", "same-site"])
def test_guard_allows_same_origin_and_same_site(api, hr_admin, guard, site):
    assert api(hr_admin).post("/api/v1/ping", {}, HTTP_SEC_FETCH_SITE=site).status_code == 200


def test_guard_allows_an_allow_listed_origin_and_the_bypass_header(api, hr_admin, guard):
    assert (
        api(hr_admin).post("/api/v1/ping", {}, HTTP_ORIGIN="https://hrms.vdtc.co.in").status_code
        == 200
    )
    assert (
        api(hr_admin)
        .post("/api/v1/ping", {}, HTTP_X_HRMS_GUARD_BYPASS="bypass-secret-123")
        .status_code
        == 200
    )
    assert_problem(
        api(hr_admin).post("/api/v1/ping", {}, HTTP_X_HRMS_GUARD_BYPASS="wrong"),
        403,
        "ORIGIN_NOT_ALLOWED",
    )


def test_guard_bypass_needs_a_configured_secret(api, hr_admin, settings):
    settings.BROWSER_ORIGIN_GUARD = True
    settings.BROWSER_GUARD_BYPASS_SECRET = ""
    assert_problem(
        api(hr_admin).post("/api/v1/ping", {}, HTTP_X_HRMS_GUARD_BYPASS=""),
        403,
        "ORIGIN_NOT_ALLOWED",
    )


def test_guard_never_blocks_reads(api, hr_admin, guard):
    assert api(hr_admin).get("/api/v1/ping", HTTP_SEC_FETCH_SITE="cross-site").status_code == 200


def test_public_writes_only_from_the_app_origin(anon_api, company, guard):
    own = anon_api.post("/api/v1/public/ping", {}, HTTP_ORIGIN="https://hrms.vdtc.co.in")
    assert own.status_code == 200
    # a company website is allowed to read public data, never to write it
    assert_problem(
        anon_api.post(
            "/api/v1/public/ping",
            {},
            HTTP_ORIGIN="https://vdtc.co.in",
            HTTP_SEC_FETCH_SITE="same-site",
        ),
        403,
        "ORIGIN_NOT_ALLOWED",
    )
    assert (
        anon_api.post("/api/v1/public/ping", {}, HTTP_SEC_FETCH_SITE="same-origin").status_code
        == 200
    )


# --- formatting ---------------------------------------------------------------------------------------------


def test_contract_examples():
    assert f.fmt_inr(600000) == "₹ 6,00,000"
    assert f.fmt_inr(12345678) == "₹ 1,23,45,678"
    assert f.fmt_inr(Decimal("1234.5")) == "₹ 1,234.50"
    assert f.fmt_inr(0) == "₹ 0" and f.fmt_inr(999) == "₹ 999" and f.fmt_inr(1000) == "₹ 1,000"
    assert f.fmt_inr(-150000) == "-₹ 1,50,000"
    moment = dt.datetime(2026, 11, 30, 9, 0, tzinfo=dt.UTC)
    assert f.fmt_time(moment) == "02:30 PM" and f.fmt_time(dt.time(9, 5)) == "09:05 AM"
    assert f.fmt_date(moment) == "30-11-2026" and f.fmt_date_long(moment) == "30 Nov 2026"
    assert f.fmt_datetime(moment) == "30-11-2026 02:30 PM"
    assert f.fmt_experience(3, 4) == "3 yrs 4 mos"
    assert (
        f.fmt_score(7.5) == "7.5"
        and f.fmt_score(7) == "7.0"
        and f.fmt_score(Decimal("6.25")) == "6.3"
    )


def test_dates_cross_midnight_in_ist_not_utc():
    late = dt.datetime(2026, 11, 30, 19, 0, tzinfo=dt.UTC)  # 12:30 AM on 01-12 in IST
    assert f.fmt_date(late) == "01-12-2026" and f.fmt_time(late) == "12:30 AM"
    assert f.to_ist(dt.datetime(2026, 11, 30, 9, 0)).hour == 14  # naive means UTC
    assert f.fmt_date(dt.date(2026, 11, 30)) == "30-11-2026"
    assert f.fmt_date_long(dt.date(2026, 12, 2)) == "02 Dec 2026"


def test_template_filters():
    engine = Engine(libraries={"hrms_format": "core.templatetags.hrms_format"})
    source = "{% load hrms_format %}{{ d|date }}|{{ d|date_long }}|{{ d|time12 }}|{{ d|datetime }}|{{ a|inr }}|{{ n|date }}|{{ n|inr }}"
    out = engine.from_string(source).render(
        Context({"d": dt.datetime(2026, 11, 30, 9, 0, tzinfo=dt.UTC), "a": 600000, "n": None})
    )
    assert out == "30-11-2026|30 Nov 2026|02:30 PM|30-11-2026 02:30 PM|₹ 6,00,000||"
    assert (
        engine.from_string("{% load hrms_format %}{{ x|inr }}").render(Context({"x": "abc"}))
        == "abc"
    )


# --- concurrency token precision ---------------------------------------------------------------------------


def test_updated_at_echoed_at_millisecond_precision_still_matches(company):
    stamp = company.updated_at
    trimmed = stamp.replace(
        microsecond=stamp.microsecond // 1000 * 1000
    ).isoformat()  # what JSON carries
    check_unchanged(company, trimmed)
    with pytest.raises(StaleWrite):
        check_unchanged(company, (stamp - dt.timedelta(seconds=1)).isoformat())


# --- cookie-based auth endpoints: the Origin must be the app's own (U02 review) ------------------------------


class CookieEndpoint(PublicAPIView):
    """Stands in for U04's /auth/refresh and /auth/logout (cookie, no bearer, no idempotency key)."""

    idempotent = False

    def post(self, request):
        return Response({"ok": True})


COOKIE_URLS = [
    path("api/v1/auth/refresh", CookieEndpoint.as_view()),
    path("api/v1/auth/logout", CookieEndpoint.as_view()),
]


@pytest.fixture
def cookie_check(settings):
    settings.COOKIE_ORIGIN_CHECK = True
    settings.BROWSER_GUARD_BYPASS_SECRET = "bypass-secret-123"
    urlpatterns.extend(COOKIE_URLS)
    yield
    for entry in COOKIE_URLS:
        urlpatterns.remove(entry)


@pytest.mark.parametrize("url", ["/api/v1/auth/refresh", "/api/v1/auth/logout"])
def test_cookie_endpoints_accept_only_the_apps_own_origin(anon_api, company, cookie_check, url):
    assert anon_api.post(url, {}, HTTP_ORIGIN="https://hrms.vdtc.co.in").status_code == 200
    for headers in (
        {},  # no Origin at all (curl, a stripped request)
        {"HTTP_ORIGIN": "https://evil.example"},
        {"HTTP_ORIGIN": "https://vdtc.co.in"},  # a company website is not the app
        {"HTTP_ORIGIN": "null"},
        {"HTTP_SEC_FETCH_SITE": "same-origin"},  # Sec-Fetch-Site alone is not enough here
        {"HTTP_SEC_FETCH_SITE": "same-site", "HTTP_ORIGIN": "https://sibling.vdtc.co.in"},
    ):
        assert_problem(anon_api.post(url, {}, **headers), 403, "ORIGIN_NOT_ALLOWED")


def test_cookie_endpoint_bypass_header_for_command_line_clients(anon_api, company, cookie_check):
    url = "/api/v1/auth/refresh"
    assert anon_api.post(url, {}, HTTP_X_HRMS_GUARD_BYPASS="bypass-secret-123").status_code == 200
    assert_problem(
        anon_api.post(url, {}, HTTP_X_HRMS_GUARD_BYPASS="wrong"), 403, "ORIGIN_NOT_ALLOWED"
    )


def test_cookie_check_does_not_touch_other_endpoints_or_reads(
    anon_api, api, hr_admin, company, cookie_check
):
    assert api(hr_admin).post("/api/v1/ping", {}).status_code == 200  # general guard is off
    assert anon_api.post("/api/v1/public/ping", {}).status_code == 200
    assert (
        anon_api.get("/api/v1/auth/refresh").status_code == 405
    )  # a read is not blocked by the check


def test_cookie_check_applies_even_when_the_general_guard_is_on_and_site_is_same_site(
    anon_api, company, cookie_check, settings
):
    settings.BROWSER_ORIGIN_GUARD = True
    url = "/api/v1/auth/refresh"
    # same-site is fine for ordinary staff writes, but the cookie endpoints need the exact origin
    assert_problem(
        anon_api.post(url, {}, HTTP_SEC_FETCH_SITE="same-site"), 403, "ORIGIN_NOT_ALLOWED"
    )
    assert (
        anon_api.post(
            url, {}, HTTP_ORIGIN="https://hrms.vdtc.co.in", HTTP_SEC_FETCH_SITE="same-origin"
        ).status_code
        == 200
    )


def test_cookie_check_can_be_switched_off_only_by_setting(
    anon_api, company, cookie_check, settings
):
    settings.COOKIE_ORIGIN_CHECK = False
    assert anon_api.post("/api/v1/auth/refresh", {}).status_code == 200


def test_origin_helpers():
    from django.test import RequestFactory

    from core.middleware import COOKIE_AUTH_PATHS, origin_is_trusted

    assert COOKIE_AUTH_PATHS == {"/api/v1/auth/refresh", "/api/v1/auth/logout"}
    factory = RequestFactory()
    assert origin_is_trusted(factory.post("/x", HTTP_ORIGIN="https://hrms.vdtc.co.in"))
    assert not origin_is_trusted(factory.post("/x"))
    assert not origin_is_trusted(factory.post("/x", HTTP_ORIGIN="https://evil.example"))


def test_cookie_check_is_on_by_default_outside_tests():
    import subprocess
    import sys

    from core.tests.test_logging import _PROD_ENV, SERVER_DIR

    code = "from django.conf import settings; print(settings.COOKIE_ORIGIN_CHECK)"
    done = subprocess.run(
        [sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, r'{SERVER_DIR}'); {code}"],
        env={**_PROD_ENV, "SYSTEMROOT": __import__("os").environ.get("SYSTEMROOT", "")},
        capture_output=True, text=True, cwd=SERVER_DIR, timeout=60,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr[-300:]
    assert done.stdout.strip() == "True"
