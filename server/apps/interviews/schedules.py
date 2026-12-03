from core.jobs import Schedule

SCHEDULES = [
    Schedule(
        name="interviews.evening_reminder",
        task="interviews.evening_reminder",
        crontab="0 18 * * *",
        queue="beat",
        description="At 18:00 IST emails every candidate whose scheduled interview is tomorrow "
        "(not declined). If it stops, candidates get no reminder the evening before; the System "
        "health screen shows the last run.",
    ),
    Schedule(
        name="interviews.unconfirmed_nudge",
        task="interviews.unconfirmed_nudge",
        crontab="0 * * * *",
        queue="beat",
        description="Hourly: sends one nudge to candidates who have not answered 48 hours after "
        "the invitation. If it stops, unanswered invitations are never chased.",
    ),
]
