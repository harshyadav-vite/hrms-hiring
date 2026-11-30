from unittest import mock

import pytest
from django.test import override_settings


@pytest.mark.django_db
def test_healthz_has_no_dependencies(client):
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


@pytest.mark.django_db
def test_readyz_ok_when_everything_is_up(client):
    with (
        mock.patch("core.health.check_redis", return_value=True),
        mock.patch("core.health.check_celery_broker", return_value=True),
        mock.patch("core.health.check_libreoffice", return_value=True),
    ):
        resp = client.get("/readyz")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert set(body["checks"]) == {"database", "redis", "celery_broker", "libreoffice"}
    assert set(body["checks"].values()) == {"ok"}


@pytest.mark.django_db
def test_readyz_503_when_redis_unreachable(client):
    with (
        mock.patch("redis.Redis.from_url", side_effect=ConnectionError("refused")),
        mock.patch("core.health.check_celery_broker", return_value=False),
        mock.patch("core.health.check_libreoffice", return_value=True),
    ):
        resp = client.get("/readyz")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "unavailable"
    assert body["checks"]["redis"] == "fail"
    assert body["checks"]["database"] == "ok"
    assert "refused" not in resp.content.decode()  # no internals


@pytest.mark.django_db
def test_readyz_503_when_database_down(client):
    with (
        mock.patch("core.health.check_database", return_value=False),
        mock.patch("core.health.check_redis", return_value=True),
        mock.patch("core.health.check_celery_broker", return_value=True),
        mock.patch("core.health.check_libreoffice", return_value=True),
    ):
        assert client.get("/readyz").status_code == 503


def test_libreoffice_check_needs_executable_path(tmp_path):
    from core.health import check_libreoffice

    with override_settings(SOFFICE_PATH=""):
        assert check_libreoffice() is False
    with override_settings(SOFFICE_PATH=str(tmp_path / "missing.exe")):
        assert check_libreoffice() is False


def test_health_probes_are_not_access_logged(client):
    from structlog.testing import capture_logs

    with capture_logs() as logs:
        client.get("/healthz")
    assert not [r for r in logs if r["event"] == "http.request"]


def test_other_requests_are_access_logged(client):
    from structlog.testing import capture_logs

    with capture_logs() as logs:
        client.get("/api/v1/does-not-exist")
    lines = [r for r in logs if r["event"] == "http.request"]
    assert lines and lines[0]["status"] == 404 and "duration_ms" in lines[0]


def test_schema_and_docs_are_404_outside_dev(client):
    for url in ("/api/schema", "/api/docs"):
        assert client.get(url).status_code == 404
