import pytest
from django.apps import apps
from django.conf import settings
from django.db import connection


def test_healthz_placeholder(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.django_db
def test_uses_separate_test_database():
    assert connection.settings_dict["NAME"] == f"test_{settings.DB_NAME}"


def test_no_admin_installed():
    assert not apps.is_installed("django.contrib.admin")
    assert "django.contrib.admin" not in settings.INSTALLED_APPS


def test_time_settings():
    assert settings.USE_TZ is True
    assert settings.TIME_ZONE == "Asia/Kolkata"
    assert settings.APPEND_SLASH is False
