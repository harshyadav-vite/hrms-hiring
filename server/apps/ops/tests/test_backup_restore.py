"""Nightly backup, restore and the restore drill.

The drill really runs pg_dump and pg_restore (local-stack binaries from .env) against this unit's
test database and restores into a scratch ``test_restore_<uuid>`` database that is dropped again.
Backups are written to pytest's tmp_path, never to the real BACKUP_DIR or the repo.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import os
import time
import uuid
from pathlib import Path

import psycopg
import pytest
from celery.exceptions import Retry
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection

from apps.ops import schedules
from apps.ops.services import backup_crypto as crypto
from apps.ops.services import run_backup as backup_module
from apps.ops.services.restore_backup import drop_database, restore_backup
from apps.ops.services.run_backup import (
    KEEP_AT_LEAST,
    db_params,
    prune_old_backups,
    run_backup,
    verify_backup_file,
)
from core.models import DocumentBlob, FailedJob, JobRun

PASS = "test-passphrase-0123456789"


@pytest.fixture
def backup_env(settings, tmp_path):
    settings.BACKUP_DIR = str(tmp_path / "backups")
    settings.BACKUP_ENCRYPTION_PASSPHRASE = PASS
    settings.BACKUP_RETENTION_DAYS = 30
    for name in ("PG_DUMP_PATH", "PG_RESTORE_PATH"):
        if not getattr(settings, name) or not Path(getattr(settings, name)).is_file():
            pytest.skip(f"{name} is not configured on this machine")
    return Path(settings.BACKUP_DIR)


def _admin():
    p = db_params()
    return psycopg.connect(
        host=p["host"], port=p["port"], user=p["user"], password=p["password"],
        dbname="postgres", autocommit=True,
    )  # fmt: skip


def _scratch_name() -> str:
    return f"test_restore_{uuid.uuid4().hex[:10]}"


def _query(dbname: str, statement: str, params=None):
    p = db_params()
    with psycopg.connect(
        host=p["host"], port=p["port"], user=p["user"], password=p["password"], dbname=dbname
    ) as conn:
        return conn.execute(statement, params or []).fetchall()


@pytest.fixture
def scratch_db():
    names: list[str] = []

    def make() -> str:
        names.append(_scratch_name())
        return names[-1]

    yield make
    with _admin() as admin:
        for name in names:
            drop_database(admin, name)
            drop_database(admin, f"{name}_restoring")


# --- schedule and task ---


def test_schedule_is_registered_at_2am_ist_on_the_heavy_queue():
    (spec,) = schedules.SCHEDULES
    assert spec.name == "ops.nightly_backup" and spec.task == "ops.nightly_backup"
    assert spec.crontab == "0 2 * * *" and spec.queue == "heavy"
    from apps.ops.tasks import nightly_backup

    assert nightly_backup.queue == "heavy" and nightly_backup.name == "ops.nightly_backup"


@pytest.mark.django_db
def test_sync_beat_schedules_creates_the_nightly_backup_in_ist():
    from django_celery_beat.models import PeriodicTask

    call_command("sync_beat_schedules")
    row = PeriodicTask.objects.get(name="ops.nightly_backup")
    assert (row.crontab.hour, row.crontab.minute) == ("2", "0")
    assert str(row.crontab.timezone) == "Asia/Kolkata" and row.queue == "heavy"


# --- run_backup ---


@pytest.mark.django_db
def test_backup_writes_one_verified_encrypted_file(backup_env):
    now = dt.datetime(2026, 12, 1, 20, 45, tzinfo=dt.UTC)  # 02:15 IST next day
    result = run_backup(now=now)
    assert result["file"] == "hrms-2026-12-02-0215.dump.enc"
    files = sorted(p.name for p in backup_env.iterdir())
    assert files == [result["file"]]  # no .part left behind
    path = backup_env / result["file"]
    assert path.stat().st_size == result["bytes"] > 0
    assert hashlib.sha256(path.read_bytes()).hexdigest() == result["sha256"]
    raw = path.read_bytes()
    assert raw.startswith(b"HRMSBK1") and b"PGDMP" not in raw[:2000]
    assert verify_backup_file(path, PASS) == result["dump_bytes"]
    assert result["verified"] is True


@pytest.mark.django_db
def test_two_backups_in_the_same_minute_do_not_overwrite(backup_env):
    now = dt.datetime(2026, 12, 1, 20, 45, 10, tzinfo=dt.UTC)
    first = run_backup(now=now)
    second = run_backup(now=now)
    assert first["file"] != second["file"] and len(list(backup_env.iterdir())) == 2


@pytest.mark.django_db
def test_backup_refuses_without_passphrase_and_writes_nothing(backup_env, settings):
    settings.BACKUP_ENCRYPTION_PASSPHRASE = ""
    with pytest.raises(crypto.BackupError, match="BACKUP_ENCRYPTION_PASSPHRASE"):
        run_backup()
    assert not backup_env.exists() or list(backup_env.iterdir()) == []


@pytest.mark.django_db
def test_failed_pg_dump_leaves_no_file_and_no_password_in_the_message(backup_env, monkeypatch):
    params = {**db_params(), "dbname": "no_such_database_u10"}
    monkeypatch.setattr(backup_module, "db_params", lambda: params)
    with pytest.raises(crypto.BackupError, match="pg_dump failed") as caught:
        run_backup()
    assert params["password"] not in str(caught.value)
    assert list(backup_env.iterdir()) == []


@pytest.mark.django_db
def test_password_goes_through_the_environment_not_the_command_line(backup_env, monkeypatch):
    seen = {}
    real_popen = backup_module.subprocess.Popen

    def spy(command, **kwargs):
        seen["command"], seen["env"] = command, kwargs["env"]
        return real_popen(command, **kwargs)

    monkeypatch.setattr(backup_module.subprocess, "Popen", spy)
    run_backup()
    password = db_params()["password"]
    assert password and password not in " ".join(seen["command"])
    assert seen["env"]["PGPASSWORD"] == password and "-Fc" in seen["command"]


@pytest.mark.django_db
def test_nightly_task_records_a_job_run_with_size_duration_and_file(backup_env):
    from apps.ops.tasks import nightly_backup

    nightly_backup.delay()
    run = JobRun.objects.get(name="ops.nightly_backup")
    assert run.state == "ok" and run.finished_at is not None
    assert run.counts["file"].endswith(".dump.enc") and run.counts["bytes"] > 0
    assert "seconds" in run.counts and len(run.counts["sha256"]) == 64
    assert PASS not in str(run.counts)


@pytest.mark.django_db
def test_failing_backup_marks_the_job_run_failed(backup_env, settings):
    from apps.ops.tasks import nightly_backup

    settings.BACKUP_ENCRYPTION_PASSPHRASE = ""
    with pytest.raises((crypto.BackupError, Retry)):  # eager mode surfaces the retry
        nightly_backup.delay()
    run = JobRun.objects.filter(name="ops.nightly_backup").latest("started_at")
    assert run.state == "failed" and "BACKUP_ENCRYPTION_PASSPHRASE" in run.error


@pytest.mark.django_db
def test_exhausted_backup_failure_becomes_a_failed_job_for_the_admin():
    from celery.signals import task_failure

    from apps.ops.tasks import nightly_backup

    task_failure.send(
        sender=nightly_backup, task_id="t1", exception=crypto.BackupError("disk full"),
        args=(), kwargs={}, einfo=None,
    )  # fmt: skip
    assert FailedJob.objects.get(task_name="ops.nightly_backup").error.startswith("BackupError")


@pytest.mark.django_db
def test_manual_command_runs_the_same_code(backup_env, capsys):
    call_command("backup_now")
    out = capsys.readouterr().out
    assert "hrms-" in out and "sha256" in out and PASS not in out
    assert JobRun.objects.filter(name="ops.manual_backup", state="ok").count() == 1


# --- retention ---


def _age(path: Path, days: float):
    stamp = time.time() - days * 86400
    os.utime(path, (stamp, stamp))


def test_retention_deletes_only_old_enc_backups(tmp_path):
    now = dt.datetime.now(dt.UTC)
    for name, days in [
        ("hrms-2026-10-01-0200.dump.enc", 60),
        ("hrms-2026-10-02-0200.dump.enc", 59),
        ("hrms-2026-11-28-0200.dump.enc", 3),
        ("hrms-2026-11-29-0200.dump.enc", 2),
        ("hrms-2026-11-30-0200.dump.enc", 1),
        ("notes.txt", 90),
        ("other.dump", 90),
        ("hrms-old.sql", 90),
    ]:
        path = tmp_path / name
        path.write_bytes(b"x")
        _age(path, days)
    deleted = prune_old_backups(tmp_path, 30, now)
    assert sorted(deleted) == ["hrms-2026-10-01-0200.dump.enc", "hrms-2026-10-02-0200.dump.enc"]
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "hrms-2026-11-28-0200.dump.enc",
        "hrms-2026-11-29-0200.dump.enc",
        "hrms-2026-11-30-0200.dump.enc",
        "hrms-old.sql",
        "notes.txt",
        "other.dump",
    ]


def test_retention_never_deletes_the_newest_backups_even_if_all_are_old(tmp_path):
    now = dt.datetime.now(dt.UTC)
    for i in range(KEEP_AT_LEAST + 2):
        path = tmp_path / f"hrms-2026-09-0{i + 1}-0200.dump.enc"
        path.write_bytes(b"x")
        _age(path, 100 - i)  # newest is the highest index
    prune_old_backups(tmp_path, 30, now)
    assert len(list(tmp_path.iterdir())) == KEEP_AT_LEAST


def test_retention_clears_stale_part_files(tmp_path):
    stale = tmp_path / "hrms-2026-11-01-0200.dump.enc.part"
    stale.write_bytes(b"x")
    _age(stale, 3)
    fresh = tmp_path / "hrms-2026-12-01-0200.dump.enc.part"
    fresh.write_bytes(b"x")
    prune_old_backups(tmp_path, 30, dt.datetime.now(dt.UTC))
    assert not stale.exists() and fresh.exists()


# --- restore: guards ---


def test_restore_refuses_the_live_database_without_i_know(backup_env, tmp_path):
    fake = tmp_path / "x.dump.enc"
    fake.write_bytes(b"x")
    for live in ("hrms", db_params()["dbname"]):
        with pytest.raises(crypto.BackupError, match="live database"):
            restore_backup(fake, target_db=live)
    with pytest.raises(CommandError, match="live database"):
        call_command("restore_backup", str(fake), target_db="hrms")


def test_restore_rejects_bad_names_and_missing_files(backup_env, tmp_path):
    with pytest.raises(crypto.BackupError, match="not found"):
        restore_backup(tmp_path / "missing.enc", target_db="scratch_one")
    fake = tmp_path / "x.dump.enc"
    fake.write_bytes(b"x")
    for bad in ("Robert'; DROP DATABASE x;--", "1abc", "a-b", ""):
        with pytest.raises(crypto.BackupError, match="Target database name"):
            restore_backup(fake, target_db=bad)


# --- the drill ---


@pytest.mark.slow
@pytest.mark.django_db(transaction=True)
def test_restore_drill_round_trip_reads_back_a_stored_document(
    backup_env, scratch_db, company, settings
):
    payload = b"%PDF-1.7\n" + os.urandom(300_000) + b"\n%%EOF\n"
    digest = hashlib.sha256(payload).hexdigest()
    DocumentBlob.objects.create(sha256=digest, data=payload, size_bytes=len(payload))
    other = b"%PDF-1.4 second " + os.urandom(2000)
    DocumentBlob.objects.create(
        sha256=hashlib.sha256(other).hexdigest(), data=other, size_bytes=len(other)
    )
    blobs_before = DocumentBlob.objects.count()

    started = time.monotonic()
    result = run_backup()
    target = scratch_db()
    restored = restore_backup(backup_env / result["file"], target_db=target)
    drill_seconds = time.monotonic() - started
    print(f"\nbackup+restore drill: {drill_seconds:.1f} s, {result['bytes']:,} encrypted bytes")

    assert restored["target"] == target and restored["tables"] > 20
    rows = _query(target, "SELECT count(*) FROM core_documentblob")
    assert rows[0][0] == blobs_before == 2
    ((stored,),) = _query(target, "SELECT data FROM core_documentblob WHERE sha256 = %s", [digest])
    assert bytes(stored) == payload and hashlib.sha256(bytes(stored)).hexdigest() == digest
    ((name,),) = _query(target, "SELECT slug FROM companies_company WHERE code = 'VDTC'")
    assert name == company.slug
    # the live (test) database was not touched by the restore
    assert DocumentBlob.objects.count() == blobs_before
    # the event log's append-only trigger came across with the schema
    ((triggers,),) = _query(
        target,
        "SELECT count(*) FROM pg_trigger WHERE tgname LIKE 'core_event%%' AND NOT tgisinternal",
    )
    assert triggers >= 1


@pytest.mark.slow
@pytest.mark.django_db(transaction=True)
def test_restore_with_wrong_passphrase_fails_cleanly_and_creates_no_database(
    backup_env, scratch_db, settings
):
    result = run_backup()
    settings.BACKUP_ENCRYPTION_PASSPHRASE = "a-different-passphrase-99"
    target = scratch_db()
    with pytest.raises(crypto.WrongPassphrase):
        restore_backup(backup_env / result["file"], target_db=target)
    with _admin() as admin:
        assert (
            admin.execute("SELECT 1 FROM pg_database WHERE datname=%s", [target]).fetchone() is None
        )


@pytest.mark.slow
@pytest.mark.django_db(transaction=True)
def test_tampered_backup_aborts_restore_and_drops_the_scratch_database(backup_env, scratch_db):
    result = run_backup()
    path = backup_env / result["file"]
    blob = bytearray(path.read_bytes())
    blob[len(blob) - 40] ^= 0x01  # inside the last frame's tag/ciphertext
    path.write_bytes(bytes(blob))
    target = scratch_db()
    with pytest.raises(crypto.BackupCorrupt):
        restore_backup(path, target_db=target)
    with _admin() as admin:
        assert (
            admin.execute("SELECT 1 FROM pg_database WHERE datname=%s", [target]).fetchone() is None
        )
    with pytest.raises(crypto.BackupCorrupt):
        verify_backup_file(path, PASS)


@pytest.mark.slow
@pytest.mark.django_db(transaction=True)
def test_restore_into_existing_database_needs_replace_and_swaps_safely(
    backup_env, scratch_db, company
):
    result = run_backup()
    path = backup_env / result["file"]
    target = scratch_db()
    restore_backup(path, target_db=target)
    with pytest.raises(crypto.BackupError, match="already exists"):
        restore_backup(path, target_db=target)
    with psycopg.connect(
        **{k: v for k, v in db_params().items() if k != "dbname"}, dbname=target, autocommit=True
    ) as conn:
        conn.execute("DELETE FROM companies_company")
    assert _query(target, "SELECT count(*) FROM companies_company")[0][0] == 0
    restore_backup(path, target_db=target, replace=True)
    assert _query(target, "SELECT count(*) FROM companies_company")[0][0] == 1
    with _admin() as admin:  # no temporary database is left behind
        leftovers = admin.execute(
            "SELECT datname FROM pg_database WHERE datname LIKE %s", [f"{target}_restoring%"]
        ).fetchall()
    assert leftovers == []


@pytest.mark.slow
@pytest.mark.django_db(transaction=True)
def test_failed_replace_keeps_the_existing_database(backup_env, scratch_db, company):
    DocumentBlob.objects.create(sha256="a" * 64, data=b"x", size_bytes=1)
    result = run_backup()
    path = backup_env / result["file"]
    target = scratch_db()
    restore_backup(path, target_db=target)
    with psycopg.connect(
        **{k: v for k, v in db_params().items() if k != "dbname"}, dbname=target, autocommit=True
    ) as conn:
        conn.execute("DELETE FROM core_documentblob")  # a marker only the existing copy has
    blob = bytearray(path.read_bytes())
    blob[len(blob) - 40] ^= 0x01
    path.write_bytes(bytes(blob))
    with pytest.raises(crypto.BackupCorrupt):
        restore_backup(path, target_db=target, replace=True)
    # the old database is still there, unchanged (the failed restore never replaced it)
    assert _query(target, "SELECT count(*) FROM core_documentblob")[0][0] == 0
    assert _query(target, "SELECT count(*) FROM companies_company")[0][0] == 1


def test_connection_helper_uses_the_active_database():
    assert db_params()["dbname"] == connection.settings_dict["NAME"]
