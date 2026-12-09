"""Celery tasks of offers. Names are explicit so the JobRun matches."""

from __future__ import annotations

from core.jobs import hrms_task, tracked_job


@hrms_task(queue="heavy", name="offers.generate_hiring_record")
@tracked_job("offers.generate_hiring_record")
def generate_hiring_record(application_id: str) -> dict:
    """Make the hiring record PDF of a hired application (LibreOffice: heavy queue). One record
    per application: a second run changes nothing."""
    from apps.offers import hiring_record

    return hiring_record.generate(application_id)
