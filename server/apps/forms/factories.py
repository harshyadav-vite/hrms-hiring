"""Factories for forms. ``application_schema()`` is a minimal valid application schema (the
locked default section of CONTRACTS section 7) for tests that need a form without the engine."""

from __future__ import annotations

import factory
from factory.django import DjangoModelFactory

from apps.forms.models import Form, FormTemplate, FormVersion
from apps.jobs.factories import JobPostFactory
from apps.requisitions.factories import CompanyFactory

DECLARATION = "I declare that the information I have given is true."


def application_schema(extra_questions: list[dict] | None = None) -> dict:
    """The default application form plus an optional second section of ``extra_questions``."""
    sections = [
        {
            "id": "sdefault",
            "title": "Your details",
            "items": [
                {
                    "id": "qfullname",
                    "type": "short_text",
                    "label": "Full name",
                    "required": True,
                    "system": "full_name",
                    "locked": True,
                    "pii": "pii",
                },
                {
                    "id": "qemail",
                    "type": "short_text",
                    "label": "Email",
                    "required": True,
                    "system": "email",
                    "locked": True,
                    "pii": "pii",
                    "validation": {"format": "email"},
                },
                {
                    "id": "qphone",
                    "type": "short_text",
                    "label": "Phone",
                    "required": True,
                    "system": "phone",
                    "locked": True,
                    "pii": "pii",
                },
                {
                    "id": "qresume",
                    "type": "file",
                    "label": "Resume",
                    "required": True,
                    "system": "resume",
                    "locked": True,
                    "pii": "pii",
                    "validation": {"accept": ["pdf"], "maxSizeMb": 5, "maxFiles": 1},
                },
                {
                    "id": "qdeclaration",
                    "type": "yes_no",
                    "label": DECLARATION,
                    "required": True,
                    "system": "declaration",
                    "locked": True,
                    "pii": "none",
                    "validation": {"mustBeTrue": True},
                },
            ],
        }
    ]
    if extra_questions:
        sections.append({"id": "sextra", "title": "More about you", "items": extra_questions})
    return {
        "schemaVersion": 1,
        "kind": "application",
        "settings": {"layout": "single"},
        "sections": sections,
    }


def compensation_question(qid: str = "qexpectedctc") -> dict:
    return {
        "id": qid,
        "type": "compensation",
        "label": "Expected CTC",
        "required": False,
        "pii": "sensitive_pii",
    }


class FormFactory(DjangoModelFactory):
    class Meta:
        model = Form

    job_post = factory.SubFactory(JobPostFactory)
    draft_schema = factory.LazyFunction(application_schema)


class FormVersionFactory(DjangoModelFactory):
    class Meta:
        model = FormVersion

    form = factory.SubFactory(FormFactory)
    version_no = factory.Sequence(lambda n: n + 1)
    schema = factory.LazyFunction(application_schema)


class FormTemplateFactory(DjangoModelFactory):
    class Meta:
        model = FormTemplate

    company = factory.SubFactory(CompanyFactory)
    name = factory.Sequence(lambda n: f"Template {n}")
    kind = "application"
    schema = factory.LazyFunction(application_schema)


def ensure_form_version(job_post, *, schema: dict | None = None, used: bool = True) -> FormVersion:
    """The job's latest form version, creating the form and version 1 if needed."""
    form, _ = Form.objects.get_or_create(
        job_post=job_post, defaults={"draft_schema": schema or application_schema()}
    )
    version = form.versions.order_by("-version_no").first()
    if version is None:
        version = FormVersion.objects.create(
            form=form, version_no=1, schema=schema or application_schema(), used=used
        )
    return version
