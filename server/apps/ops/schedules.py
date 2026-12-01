from core.jobs import Schedule

SCHEDULES = [
    Schedule(
        name="ops.nightly_backup",
        task="ops.nightly_backup",
        crontab="0 2 * * *",
        queue="heavy",
        description="Nightly encrypted database backup (02:00 IST). The technical admin sees a "
        "failed or missing backup on System health; the app being down means no backup "
        "(ADR-U10-01).",
    ),
]
