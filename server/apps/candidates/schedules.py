from core.jobs import Schedule

SCHEDULES = [
    Schedule(
        name="candidates.purge_pending_uploads",
        task="candidates.purge_pending_uploads",
        crontab="30 3 * * *",
        queue="beat",
        description="Deletes resumes and other files that candidates uploaded on the apply form "
        "but never submitted, after 24 hours (03:30 IST). If it stops, unsubmitted CVs stay in "
        "the database; the System health screen shows the last run.",
    ),
]
