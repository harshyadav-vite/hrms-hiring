"""System health, job runs, failed jobs and backups: permissions, shapes and the state changes."""

from __future__ import annotations

import datetime as dt
import hashlib

import pytest
from django.utils import timezone

from apps.ops import selectors
from apps.ops.services.failed_jobs import resolve_failed_job, retry_failed_job
from core.jobs import hrms_task
from core.models import DocumentBlob, FailedJob, JobRun, OutboundMessage
from core.testing.asserts import assert_event, assert_problem, assert_runs_twice

pytestmark = pytest.mark.django_db

CALLS: list = []


@hrms_task(name="tests.ops.retry_probe")
def retry_probe(*args, **kwargs):
    CALLS.append((args, kwargs))


@pytest.fixture(autouse=True)
def _reset():
    CALLS.clear()


GET_URLS = [
    "/api/v1/admin/health",
    "/api/v1/admin/job-runs",
    "/api/v1/admin/failed-jobs",
    "/api/v1/admin/backups",
]
POST_URLS = [
    ("/api/v1/admin/failed-jobs/{id}/retry", {}),
    ("/api/v1/admin/failed-jobs/{id}/resolve", {"reason": "Fixed by hand"}),
]


def make_failed(**kw) -> FailedJob:
    defaults = dict(
        task_name="tests.ops.retry_probe",
        task_id="t-1",
        args={"args": ["a1"], "kwargs": {"message_id": "m1"}},
        error="RuntimeError: boom",
        failed_at=timezone.now(),
    )
    defaults.update(kw)
    return FailedJob.objects.create(**defaults)


# --- permissions ---


@pytest.mark.parametrize("url", GET_URLS)
def test_only_the_technical_admin_may_read(
    api, anon_api, tech_admin, make_user, company, other_company, url
):
    assert api(tech_admin).get(url).status_code == 200
    assert_problem(anon_api.get(url), 401, "NOT_AUTHENTICATED")
    roles = ["hr_admin", "recruiter", "hiring_manager", "panel_member"]
    for co in (company, other_company):
        for role in roles:
            user = make_user(company=co, roles=[role])
            assert_problem(api(user).get(url), 403, "FORBIDDEN")
    multi = make_user(
        company=company, roles=roles
    )  # every role at once is still not a technical admin
    assert_problem(api(multi).get(url), 403, "FORBIDDEN")


@pytest.mark.parametrize(("url", "body"), POST_URLS)
def test_only_the_technical_admin_may_change_failed_jobs(
    api, anon_api, hr_admin, recruiter, hiring_manager, panel_user, tech_admin, url, body
):
    job = make_failed()
    target = url.format(id=job.id)
    assert_problem(anon_api.post(target, body), 401, "NOT_AUTHENTICATED")
    for user in (hr_admin, recruiter, hiring_manager, panel_user):
        assert_problem(api(user).post(target, body), 403, "FORBIDDEN")
    job.refresh_from_db()
    assert job.retried_at is None and job.resolved_at is None
    assert api(tech_admin).post(target, body).status_code == 200


def test_permission_keys_are_technical_admin_only():
    from core.permissions import registry

    for key in ("events.view", "system.health.view"):
        assert key in registry.PERMISSION_KEYS
        assert all(key not in perms for perms in registry.ROLE_BUNDLES.values())


# --- health ---


def test_health_shape_for_the_screen(api, tech_admin, settings, tmp_path):
    settings.BACKUP_DIR = str(tmp_path)
    settings.LOG_FILE_DIR = str(tmp_path)
    data = b"%PDF-1.7 test bytes" * 50
    DocumentBlob.objects.create(
        sha256=hashlib.sha256(data).hexdigest(), data=data, size_bytes=len(data)
    )
    JobRun.objects.create(name="x.job", started_at=timezone.now(), state="ok")
    make_failed()
    body = api(tech_admin).get("/api/v1/admin/health").json()
    assert {
        "generatedAt", "app", "database", "eventPartitions", "redis", "workers", "beat",
        "messages", "jobs", "backup", "libreoffice", "disk",
    } <= set(body)  # fmt: skip
    db = body["database"]
    assert db["status"] == "ok" and db["sizeBytes"] > 0 and 1 <= len(db["topTables"]) <= 10
    assert db["documents"] == {"count": 1, "totalBytes": len(data)}
    assert body["eventPartitions"]["status"] in {"ok", "missing"}
    assert body["jobs"]["openFailedJobs"] == 1 and len(body["jobs"]["recentRuns"]) == 1
    assert body["jobs"]["failedJobs"][0]["taskName"] == "tests.ops.retry_probe"
    assert body["backup"]["status"] == "none"
    assert body["libreoffice"]["status"] in {"ok", "missing"}
    assert body["disk"]["backupDir"]["freeBytes"] > 0 and body["disk"]["logDir"]["totalBytes"] > 0
    assert body["app"]["environment"] == "test"


def test_redis_down_still_returns_200_with_unreachable(api, tech_admin, settings):
    settings.CELERY_BROKER_URL = "redis://127.0.0.1:1/0"  # nothing listens here
    resp = api(tech_admin).get("/api/v1/admin/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["redis"] == {"status": "unreachable", "queues": {}}
    assert body["workers"]["status"] == "unknown"
    assert body["database"]["status"] == "ok"  # everything else still reported


def test_redis_queue_depth_uses_the_key_prefix(api, tech_admin, monkeypatch, settings):
    seen = []

    class FakeRedis:
        def ping(self):
            return True

        def llen(self, key):
            seen.append(key)
            return {"main:default": 3, "main:heavy": 1, "main:beat": 0}[key]

    settings.CELERY_KEY_PREFIX = "main"
    import redis

    monkeypatch.setattr(redis.Redis, "from_url", staticmethod(lambda *a, **k: FakeRedis()))
    assert selectors.probe_redis() == {
        "status": "ok", "queues": {"default": 3, "heavy": 1, "beat": 0},
    }  # fmt: skip
    assert seen == ["main:default", "main:heavy", "main:beat"]


def test_a_failing_probe_does_not_break_the_page(api, tech_admin, monkeypatch):
    def boom():
        raise RuntimeError("db hiccup")

    monkeypatch.setattr(selectors, "probe_database", boom)
    body = api(tech_admin).get("/api/v1/admin/health").json()
    assert body["database"] == {"status": "error"}
    assert body["jobs"]["status"] == "ok"


def test_worker_ping_reports_nodes(monkeypatch):
    import config.celery as celery_module

    class Inspect:
        def ping(self):
            return {"celery@host1": {"ok": "pong"}}

    monkeypatch.setattr(celery_module.app.control, "inspect", lambda timeout=1: Inspect())
    assert selectors.probe_workers("ok") == {"status": "ok", "count": 1, "nodes": ["celery@host1"]}
    assert selectors.probe_workers("unreachable")["status"] == "unknown"


def test_beat_heartbeat_ok_then_late():
    now = timezone.now()
    assert selectors.probe_beat(now)["status"] == "none"
    run = JobRun.objects.create(
        name=selectors.HEARTBEAT_JOB, started_at=now - dt.timedelta(minutes=5), state="ok"
    )
    assert selectors.probe_beat(now)["status"] == "ok"
    run.started_at = now - dt.timedelta(hours=2)
    run.save()
    late = selectors.probe_beat(now)
    assert late["status"] == "late" and late["age_seconds"] >= 7200


def test_backup_probe_ok_stale_failed():
    now = timezone.now()
    assert selectors.probe_backup(now)["status"] == "none"
    ok = JobRun.objects.create(
        name="ops.nightly_backup", started_at=now - dt.timedelta(hours=3), state="ok",
        counts={"file": "hrms-2026-12-01-0200.dump.enc", "bytes": 1234, "seconds": 2.5, "verified": True},
    )  # fmt: skip
    probe = selectors.probe_backup(now)
    assert probe["status"] == "ok" and probe["bytes"] == 1234 and probe["age_hours"] == 3.0
    assert probe["file"] == "hrms-2026-12-01-0200.dump.enc" and probe["verified"] is True
    ok.started_at = now - dt.timedelta(hours=30)
    ok.save()
    assert selectors.probe_backup(now)["status"] == "stale"
    JobRun.objects.create(
        name="ops.nightly_backup", started_at=now, state="failed", error="BackupError: disk full"
    )
    failed = selectors.probe_backup(now)
    assert failed["status"] == "failed" and "disk full" in failed["error"]


def test_message_counts_cover_the_last_24_hours(company):
    def message(state, age_hours):
        OutboundMessage.objects.create(
            company=company, email_type="otp", to=["a@b.test"], subject="s", body_html="b",
            body_hash="h" * 64, state=state, queued_at=timezone.now() - dt.timedelta(hours=age_hours),
        )  # fmt: skip

    message("queued", 1)
    message("failed", 2)
    message("failed", 30)  # outside the window
    message("sent", 3)
    result = selectors.probe_messages()
    assert (result["queued"], result["failed"], result["sent"]) == (1, 1, 1)


# --- job runs ---


def test_job_runs_list_filters_and_hides_export_internals(api, tech_admin):
    now = timezone.now()
    JobRun.objects.create(name="a.ok", started_at=now - dt.timedelta(hours=1), state="ok",
                          counts={"deleted": 4, "secret": "ENCRYPTED-SEARCH", "query": "x=1",
                                  "view": "apps.x.View", "api_token": "tok"})  # fmt: skip
    JobRun.objects.create(name="b.bad", started_at=now, state="failed", error="Boom: x")
    client = api(tech_admin)
    body = client.get("/api/v1/admin/job-runs").json()
    assert body["count"] == 2 and [r["name"] for r in body["results"]] == ["b.bad", "a.ok"]
    ok_row = body["results"][1]
    assert ok_row["counts"] == {"deleted": 4, "apiToken": "[redacted]"}
    assert "ENCRYPTED-SEARCH" not in str(body) and "apps.x.View" not in str(body)
    assert client.get("/api/v1/admin/job-runs?state=failed").json()["count"] == 1
    assert client.get("/api/v1/admin/job-runs?search=Boom").json()["count"] == 1
    assert client.get("/api/v1/admin/job-runs?name=a.").json()["count"] == 1
    assert client.get("/api/v1/admin/job-runs?state=weird").status_code == 400
    assert client.get("/api/v1/admin/job-runs?sort=-name").json()["results"][0]["name"] == "b.bad"


# --- failed jobs ---


def test_failed_job_list_with_status_filter_and_redacted_args(api, tech_admin):
    make_failed(args={"args": [], "kwargs": {"password": "hunter2"}})
    make_failed(task_name="tests.other", retried_at=timezone.now() - dt.timedelta(hours=2))
    make_failed(task_name="tests.done", resolved_at=timezone.now())
    client = api(tech_admin)
    body = client.get("/api/v1/admin/failed-jobs").json()
    assert body["count"] == 3 and "hunter2" not in str(body)
    assert client.get("/api/v1/admin/failed-jobs?status=open").json()["count"] == 1
    assert client.get("/api/v1/admin/failed-jobs?status=retried").json()["count"] == 1
    assert client.get("/api/v1/admin/failed-jobs?status=resolved").json()["count"] == 1
    assert client.get("/api/v1/admin/failed-jobs?status=open,retried").json()["count"] == 2
    statuses = {r["taskName"]: r["status"] for r in body["results"]}
    assert statuses == {
        "tests.ops.retry_probe": "open",
        "tests.other": "retried",
        "tests.done": "resolved",
    }


def test_retry_reenqueues_same_task_and_args_and_records_it(api, tech_admin, on_commit):
    job = make_failed()
    with on_commit():
        resp = api(tech_admin).post(f"/api/v1/admin/failed-jobs/{job.id}/retry")
    assert resp.status_code == 200 and resp.json()["status"] == "retry_pending"
    assert CALLS == [(("a1",), {"message_id": "m1"})]
    job.refresh_from_db()
    assert job.retried_at is not None and job.updated_by_id == tech_admin.id
    assert_event("ops.failed_job.retried", subject=job)


def test_retry_runs_twice_second_is_refused_while_pending(tech_admin, on_commit):
    job = make_failed()

    def run():
        with on_commit():
            return retry_failed_job(job.id, actor=tech_admin)

    assert_runs_twice(run, code="RETRY_PENDING")
    assert len(CALLS) == 1  # the second run enqueued nothing


def test_retry_api_second_call_is_a_409(api, tech_admin, on_commit):
    job = make_failed()
    client = api(tech_admin)
    with on_commit():
        assert client.post(f"/api/v1/admin/failed-jobs/{job.id}/retry").status_code == 200
    assert_problem(client.post(f"/api/v1/admin/failed-jobs/{job.id}/retry"), 409, "RETRY_PENDING")
    assert len(CALLS) == 1


def test_retry_allowed_again_once_the_pending_window_passed(tech_admin, on_commit):
    job = make_failed(
        retried_at=timezone.now() - selectors.RETRY_PENDING_FOR - dt.timedelta(minutes=1)
    )
    with on_commit():
        retry_failed_job(job.id, actor=tech_admin)
    assert len(CALLS) == 1


def test_retry_refused_for_resolved_unknown_task_and_redacted_args(tech_admin, on_commit):
    from core.errors import StateNotAllowed

    cases = [
        (make_failed(resolved_at=timezone.now()), "ALREADY_RESOLVED"),
        (make_failed(task_name="no.such.task"), "TASK_UNKNOWN"),
        (make_failed(args={"args": [], "kwargs": {"password": "[redacted]"}}), "ARGS_REDACTED"),
    ]
    for job, code in cases:
        with pytest.raises(StateNotAllowed) as caught, on_commit():
            retry_failed_job(job.id, actor=tech_admin)
        assert caught.value.code == code
        job.refresh_from_db()
        assert job.retried_at is None
    assert CALLS == []


def test_retry_unknown_id_is_404(api, tech_admin):
    resp = api(tech_admin).post(
        "/api/v1/admin/failed-jobs/018f0000-0000-7000-8000-000000000000/retry"
    )
    assert_problem(resp, 404, "NOT_FOUND")


def test_resolve_needs_a_reason_and_runs_once(api, tech_admin):
    job = make_failed()
    url = f"/api/v1/admin/failed-jobs/{job.id}/resolve"
    client = api(tech_admin)
    assert client.post(url, {}).status_code == 400
    assert client.post(url, {"reason": "no"}).status_code == 400
    resp = client.post(url, {"reason": "Re-sent the email by hand"})
    assert resp.status_code == 200 and resp.json()["status"] == "resolved"
    assert_problem(client.post(url, {"reason": "again please"}), 409, "ALREADY_RESOLVED")
    assert_event("ops.failed_job.resolved", subject=job)
    from core.models import Event

    assert Event.objects.get(event_type="ops.failed_job.resolved").payload["reason"] == (
        "Re-sent the email by hand"
    )


def test_resolve_runs_twice_service(tech_admin):
    job = make_failed()
    assert_runs_twice(
        lambda: resolve_failed_job(job.id, actor=tech_admin, reason="done by hand"),
        code="ALREADY_RESOLVED",
    )


# --- backups ---


def test_backup_list_shows_only_backup_files_newest_first(api, tech_admin, settings, tmp_path):
    import os
    import time

    settings.BACKUP_DIR = str(tmp_path)
    (tmp_path / "hrms-2026-11-30-0200.dump.enc").write_bytes(b"1" * 10)
    (tmp_path / "hrms-2026-12-01-0200.dump.enc").write_bytes(b"2" * 20)
    (tmp_path / "notes.txt").write_bytes(b"x")
    old = time.time() - 86400
    os.utime(tmp_path / "hrms-2026-11-30-0200.dump.enc", (old, old))
    body = api(tech_admin).get("/api/v1/admin/backups").json()
    assert [f["name"] for f in body["results"]] == [
        "hrms-2026-12-01-0200.dump.enc",
        "hrms-2026-11-30-0200.dump.enc",
    ]
    assert body["results"][0]["bytes"] == 20 and body["count"] == 2
    assert "path" not in str(body).lower() and str(tmp_path) not in str(body)


def test_backup_list_with_no_folder_is_empty(api, tech_admin, settings, tmp_path):
    settings.BACKUP_DIR = str(tmp_path / "missing")
    assert api(tech_admin).get("/api/v1/admin/backups").json() == {"results": [], "count": 0}
