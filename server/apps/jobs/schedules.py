from core.jobs import Schedule

SCHEDULES = [
    Schedule(
        name="jobs.auto_close",
        task="jobs.auto_close",
        every_seconds=300,
        queue="beat",
        description="Closes published and paused job posts after 23:59 IST on their closing "
        "date. If it stops, posts stay open past the date and candidates can still apply; the "
        "System health screen shows the last run.",
    ),
]
