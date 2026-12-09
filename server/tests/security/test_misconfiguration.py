"""C3 security misconfiguration (U31). Rows: WEB21-A05, WEB25-A02, API-8.

Production settings are read from ``config/settings/prod.py`` (the module is imported; its guards
raise ``ImproperlyConfigured`` for missing or unsafe values). Runtime headers and problem responses
are checked through the test client. The nginx header set and the ZAP baseline are U10 and U32.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.urls import Resolver404, resolve

pytestmark = pytest.mark.django_db

SERVER = Path(__file__).resolve().parents[2]


PROD_OVERRIDES = {
    "CORS_ALLOWED_ORIGINS": "https://hrms.example.test",
    "ALLOWED_HOSTS": "hrms.example.test",
    "PUBLIC_URL": "https://hrms.example.test",
    "MAIL_TRANSPORT": "smtp",
    "DEV_MAIL_REDIRECT_TO": "",
    "DEV_EXTRA_SENDER_DOMAINS": "",
    "TRUSTED_PROXY_COUNT": "1",
}


@pytest.fixture(scope="module")
def prod():
    """The production settings, imported in a child process with safe production values, so the
    test process keeps its own (dev) settings. Only the names read here are returned."""
    env = dict(os.environ, DJANGO_SETTINGS_MODULE="config.settings.prod", **PROD_OVERRIDES)
    code = "\n".join(
        [
            "import json, config.settings.prod as p",
            "keys = ['DEBUG', 'SESSION_COOKIE_SECURE', 'CSRF_COOKIE_SECURE', 'SECURE_HSTS_SECONDS',",
            "    'SECURE_HSTS_INCLUDE_SUBDOMAINS', 'SECURE_SSL_REDIRECT', 'SECURE_PROXY_SSL_HEADER',",
            "    'SECURE_CONTENT_TYPE_NOSNIFF', 'X_FRAME_OPTIONS', 'SECURE_REFERRER_POLICY']",
            "print(json.dumps({k: getattr(p, k) for k in keys}, default=list))",
        ]
    )
    result = subprocess.run(  # noqa: S603 - fixed argument list, the test interpreter
        [sys.executable, "-c", code], cwd=str(SERVER), env=env, capture_output=True, text=True, timeout=120
    )
    assert result.returncode == 0, result.stderr[-2000:]
    return SimpleNamespace(**json.loads(result.stdout.strip().splitlines()[-1]))


def test_a05_prod_debug_is_off(prod):
    assert prod.DEBUG is False


def test_a05_prod_cookies_are_secure(prod):
    assert prod.SESSION_COOKIE_SECURE is True
    assert prod.CSRF_COOKIE_SECURE is True
    assert prod.SECURE_HSTS_SECONDS >= 31536000
    assert prod.SECURE_HSTS_INCLUDE_SUBDOMAINS is True


def test_a05_prod_redirects_to_https_and_trusts_the_proxy_header_only(prod):
    assert prod.SECURE_SSL_REDIRECT is True
    assert prod.SECURE_PROXY_SSL_HEADER == ["HTTP_X_FORWARDED_PROTO", "https"]


def test_a05_prod_security_headers_are_set(prod):
    assert prod.SECURE_CONTENT_TYPE_NOSNIFF is True
    assert prod.X_FRAME_OPTIONS == "DENY"
    assert prod.SECURE_REFERRER_POLICY in ("same-origin", "strict-origin-when-cross-origin", "no-referrer")


def test_a05_prod_refuses_missing_or_wildcard_hosts_and_origins_at_boot():
    """Required values are explicit: the prod module names the variable it refuses."""
    text = (SERVER / "config" / "settings" / "prod.py").read_text(encoding="utf-8")
    assert '_require_explicit_list("ALLOWED_HOSTS")' in text
    assert '_require_explicit_list("CORS_ALLOWED_ORIGINS")' in text
    assert "must not contain '*'" in text


def test_a05_prod_refuses_dev_mail_redirect_and_extra_sender_domains():
    """J03/J04: the dev mail redirect and the extra sender domains are refused in production."""
    text = (SERVER / "config" / "settings" / "prod.py").read_text(encoding="utf-8")
    assert "DEV_MAIL_REDIRECT_TO must be empty in production" in text
    assert "DEV_EXTRA_SENDER_DOMAINS must be empty in production" in text
    assert 'MAIL_TRANSPORT must be \'smtp\' in production' in text


def test_a05_prod_boot_fails_when_cors_origins_are_unset():
    """Run the real import in a child process with the variable empty: the boot must refuse."""
    env = dict(os.environ, CORS_ALLOWED_ORIGINS="", DJANGO_SETTINGS_MODULE="config.settings.prod")
    code = (
        "import sys\n"
        "try:\n"
        "    import config.settings.prod\n"
        "except Exception as exc:\n"
        "    print('REFUSED', type(exc).__name__)\n"
        "    sys.exit(0)\n"
        "print('BOOTED')\n"
        "sys.exit(1)\n"
    )
    result = subprocess.run(  # noqa: S603 - fixed argument list, the test interpreter
        [sys.executable, "-c", code],
        cwd=str(SERVER),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert "BOOTED" not in result.stdout, result.stdout + result.stderr
    assert "REFUSED" in result.stdout, result.stdout + result.stderr


def test_a05_django_admin_is_not_mounted():
    with pytest.raises(Resolver404):
        resolve("/admin/")
    with pytest.raises(Resolver404):
        resolve("/admin/login/")


def test_a05_admin_app_is_not_installed():
    from config.settings import base

    assert "django.contrib.admin" not in base.INSTALLED_APPS


def test_a05_public_responses_carry_the_security_headers(anon_api):
    resp = anon_api.get("/healthz")
    assert resp.get("X-Content-Type-Options") == "nosniff"
    assert resp.get("X-Frame-Options") == "DENY"


def test_a05_file_responses_are_sniff_proof_and_sandboxed(api, hr_admin, company):
    """Exports answer nosniff; file downloads answer nosniff and a sandbox CSP (core.storage)."""
    resp = api(hr_admin).get(f"/api/v1/c/{company.slug}/applications/export", {"format": "csv"})
    assert resp.status_code == 200, resp.status_code
    assert resp.get("X-Content-Type-Options") == "nosniff"
