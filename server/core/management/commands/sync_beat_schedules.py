"""Upsert django-celery-beat rows from every app's ``schedules.py`` (CONTRACTS section 4.15).

Run by ``reset-db.ps1``, ``dev-up.ps1`` and ``deploy.sh``. Idempotent: running it twice changes
nothing. Rows whose name no app declares any more are removed (Celery's own ``celery.*`` entries
are left alone).
"""

from __future__ import annotations

from importlib import import_module

import structlog
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django_celery_beat.models import CrontabSchedule, IntervalSchedule, PeriodicTask

from core.jobs import Schedule

log = structlog.get_logger("hrms.jobs")


def declared_schedules() -> list[Schedule]:
    found: list[Schedule] = []
    for module_name in ["core.schedules", *[f"apps.{n}.schedules" for n in settings.HRMS_APPS]]:
        found.extend(getattr(import_module(module_name), "SCHEDULES", []))
    names = [s.name for s in found]
    duplicates = {n for n in names if names.count(n) > 1}
    if duplicates:
        raise CommandError(f"Duplicate schedule name(s): {sorted(duplicates)}")
    return found


def _schedule_fields(spec: Schedule) -> dict:
    if spec.crontab is not None:
        minute, hour, dom, month, dow = spec.crontab.split()
        crontab, _ = CrontabSchedule.objects.get_or_create(
            minute=minute,
            hour=hour,
            day_of_month=dom,
            month_of_year=month,
            day_of_week=dow,
            timezone=settings.CELERY_TIMEZONE,
        )
        return {"crontab": crontab, "interval": None}
    interval, _ = IntervalSchedule.objects.get_or_create(
        every=spec.every_seconds, period=IntervalSchedule.SECONDS
    )
    return {"interval": interval, "crontab": None}


class Command(BaseCommand):
    help = "Create, update and remove periodic tasks so they match the apps' schedules.py files."

    @transaction.atomic
    def handle(self, *args, **options):
        specs = declared_schedules()
        created = updated = 0
        for spec in specs:
            wanted = {
                "task": spec.task,
                "queue": spec.queue,
                "description": spec.description,
                "enabled": True,
                **_schedule_fields(spec),
            }
            task, was_created = PeriodicTask.objects.get_or_create(name=spec.name, defaults=wanted)
            if was_created:
                created += 1
                continue
            changed = [k for k, v in wanted.items() if getattr(task, k) != v]
            if changed:
                for key in changed:
                    setattr(task, key, wanted[key])
                task.save()
                updated += 1
        declared = {s.name for s in specs}
        stale = PeriodicTask.objects.exclude(name__in=declared).exclude(name__startswith="celery.")
        removed = stale.count()
        for row in stale:
            row.delete()
        log.info("beat.synced", created=created, updated=updated, removed=removed)
        self.stdout.write(f"Schedules: {created} created, {updated} updated, {removed} removed")
