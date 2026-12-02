"""Reads for forms. ``published_version`` is what U15 (job page) and U20 (apply) serve."""

from __future__ import annotations

from apps.forms.models import Form, FormTemplate, FormVersion


def get_form(job) -> Form | None:
    return Form.objects.filter(job_post=job).first()


def published_version(job) -> FormVersion | None:
    """The latest published version of the job's application form, or ``None`` when the form was
    never published. Immutable once ``used``; a newer publish gives new applicants a new version."""
    return (
        FormVersion.objects.filter(form__job_post=job)
        .order_by("-version_no")
        .select_related("form")
        .first()
    )


def latest_version(form: Form) -> FormVersion | None:
    return form.versions.order_by("-version_no").first()


def version_payload(version: FormVersion | None) -> dict | None:
    if version is None:
        return None
    return {
        "version_no": version.version_no,
        "published_at": version.published_at,
        "used": version.used,
    }


def templates_for(company, kind: str = "application"):
    return FormTemplate.objects.filter(company=company, kind=kind).order_by("name")


def get_template(company, template_id) -> FormTemplate | None:
    try:
        return FormTemplate.objects.filter(
            company=company, kind="application", pk=template_id
        ).first()
    except (ValueError, TypeError):
        return None
