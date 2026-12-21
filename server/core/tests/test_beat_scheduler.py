"""Celery beat's DatabaseScheduler under Django's zoneinfo timezones (U40).

django-celery-beat 2.1.0 called pytz's ``.localize()`` and made ``celery -A config beat`` exit at start
with ``'zoneinfo.ZoneInfo' object has no attribute 'localize'``. These tests build the real scheduler
from the rows ``sync_beat_schedules`` writes and run its due-time arithmetic in IST, so that cannot come
back unnoticed.
"""

from __future__ import annotations

import datetime as dt
from unittest import mock
from zoneinfo import ZoneInfo

import pytest
from celery import current_app
from django.core.management import call_command
from django_celery_beat.models import CrontabSchedule, PeriodicTask
from django_celery_beat.schedulers import DatabaseScheduler, ModelEntry

IST = ZoneInfo("Asia/Kolkata")

pytestmark = pytest.mark.django_db


def _entry(name: str, crontab: str, last_run: dt.datetime) -> ModelEntry:
    minute, hour, dom, month, dow = crontab.split()
    schedule = CrontabSchedule.objects.create(
        minute=minute,
        hour=hour,
        day_of_month=dom,
        month_of_year=month,
        day_of_week=dow,
        timezone="Asia/Kolkata",
    )
    task = PeriodicTask.objects.create(
        name=name, task="tests.beat_probe", crontab=schedule, last_run_at=last_run
    )
    return ModelEntry(task, app=current_app)


def test_celery_and_the_schedule_use_zoneinfo_not_pytz():
    assert getattr(current_app.timezone, "key", None) == "Asia/Kolkata"
    assert not hasattr(current_app.timezone, "localize")
    crontab = CrontabSchedule(hour="18", minute="0", timezone="Asia/Kolkata")
    assert crontab.schedule.tz.key == "Asia/Kolkata"


def test_evening_reminder_is_due_after_18_00_ist(freeze_ist):
    freeze_ist("10-12-2026 18:00")
    entry = _entry("u40.evening", "0 18 * * *", dt.datetime(2026, 12, 9, 18, 0, 5, tzinfo=IST))
    due, next_check = entry.is_due()
    assert due is True
    assert 0 < next_check <= 24 * 3600  # next run: 11-12-2026 18:00 IST


def test_evening_reminder_is_not_due_before_18_00_ist_and_says_when(freeze_ist):
    freeze_ist("10-12-2026 17:59")
    entry = _entry("u40.early", "0 18 * * *", dt.datetime(2026, 12, 9, 18, 0, 5, tzinfo=IST))
    due, next_check = entry.is_due()
    assert due is False
    assert next_check == pytest.approx(60, abs=2)


def test_ist_wall_clock_is_used_not_utc(freeze_ist):
    """10:00 IST is 04:30 UTC: a UTC reading would make the documents reminder fire at the wrong hour."""
    freeze_ist("10-12-2026 04:30")  # 04:30 IST: nothing due
    early = _entry("u40.docs", "0 10 * * *", dt.datetime(2026, 12, 9, 10, 0, 5, tzinfo=IST))
    assert early.is_due()[0] is False
    freeze_ist("10-12-2026 10:00")
    assert early.is_due()[0] is True


def test_database_scheduler_builds_from_synced_rows_and_sends_the_due_task(freeze_ist):
    call_command("sync_beat_schedules")
    freeze_ist("10-12-2026 03:31")
    # Everything declared is due once; mark all but the 03:30 purge as just run, then tick.
    now = dt.datetime(2026, 12, 10, 3, 31, tzinfo=IST)
    PeriodicTask.objects.exclude(name__startswith="celery.").update(last_run_at=now)
    purge = PeriodicTask.objects.filter(crontab__hour="3", crontab__minute="30").first()
    assert purge is not None, "no 03:30 IST schedule is declared"
    PeriodicTask.objects.filter(pk=purge.pk).update(last_run_at=now - dt.timedelta(days=1))

    sent: list[str] = []
    # The scheduler calls close_old_connections() as a daemon would between ticks; inside the test
    # transaction that would drop the connection, so it is a no-op here.
    with (
        mock.patch("django_celery_beat.schedulers.close_old_connections"),
        mock.patch.object(
            DatabaseScheduler, "apply_async", lambda self, entry, **kw: sent.append(entry.name)
        ),
        # tick() builds ``self.producer`` first, and that opens a real broker connection whose
        # retry never ends when Redis is down. Nothing is published here (apply_async is replaced).
        mock.patch.object(DatabaseScheduler, "producer", mock.MagicMock()),
    ):
        scheduler = DatabaseScheduler(app=current_app)
        scheduler.tick()
    assert purge.name in sent
    # Every other synced entry has a finite next-run time computed under IST.
    for name, entry in scheduler.schedule.items():
        if name.startswith("celery."):
            continue
        due, next_check = entry.is_due()
        assert isinstance(next_check, (int, float)), name
    # Close it while the database is still there: left to the garbage collector it would sync after
    # the test database is dropped and log "database does not exist" at exit.
    with mock.patch("django_celery_beat.schedulers.close_old_connections"):
        scheduler.close()


def test_every_synced_crontab_is_ist_and_has_a_next_run():
    call_command("sync_beat_schedules")
    crontabs = CrontabSchedule.objects.filter(periodictask__isnull=False).distinct()
    assert crontabs.exists()
    for row in crontabs:
        assert str(row.timezone) == "Asia/Kolkata", row
        remaining = row.schedule.remaining_estimate(dt.datetime.now(IST))
        assert remaining.total_seconds() >= 0


def test_django_celery_beat_has_no_unapplied_model_changes():
    """``makemigrations --check`` for the package: its models and its own migrations agree (the old
    project note in settings/base.py wants no project-side migration for it)."""
    call_command("makemigrations", "django_celery_beat", "--check", "--dry-run")
