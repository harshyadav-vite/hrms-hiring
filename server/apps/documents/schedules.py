from core.jobs import Schedule

SCHEDULES = [
    Schedule(
        name="documents.due_reminder",
        task="documents.due_reminder",
        crontab="0 10 * * *",
        queue="beat",
        description="Emails candidates whose requested documents are due in two days, at 10:00 "
        "IST. If it stops, candidates get no reminder and more requests go overdue; the System "
        "health screen shows the last run.",
    ),
]
