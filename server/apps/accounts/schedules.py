from core.jobs import Schedule

SCHEDULES = [
    Schedule(
        name="accounts.deactivate_dormant",
        task="accounts.deactivate_dormant",
        crontab="0 3 * * *",
        queue="beat",
        description="Deactivates staff accounts with no sign-in for 90 days. If it stops, "
        "unused accounts stay active; the System health screen shows the last run.",
    )
]
