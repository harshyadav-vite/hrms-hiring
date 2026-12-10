"""Factories for document checklists, requests and submissions."""

from __future__ import annotations

import datetime as dt

import factory
from django.utils import timezone
from factory.django import DjangoModelFactory

from apps.applications.factories import ApplicationFactory
from apps.documents.models import (
    ChecklistTemplate,
    DocumentChecklist,
    DocumentRequest,
    DocumentSubmission,
)
from apps.jobs.factories import JobPostFactory
from apps.requisitions.factories import CompanyFactory, UserFactory


def checklist_schema() -> dict:
    """A small checklist: one required file item and one date item (CONTRACTS section 7)."""
    return {
        "schemaVersion": 1,
        "kind": "checklist",
        "settings": {"layout": "single"},
        "sections": [
            {
                "id": "sidentity",
                "title": "Identity",
                "items": [
                    {
                        "id": "qpancard",
                        "type": "file",
                        "label": "PAN card",
                        "required": True,
                        "pii": "pii",
                        "validation": {"accept": ["pdf", "jpg"], "maxSizeMb": 5},
                    },
                    {
                        "id": "qbirthdate",
                        "type": "date",
                        "label": "Date of birth",
                        "required": True,
                        "pii": "pii",
                    },
                ],
            }
        ],
    }


class DocumentChecklistFactory(DjangoModelFactory):
    class Meta:
        model = DocumentChecklist

    job_post = factory.SubFactory(JobPostFactory)
    schema = factory.LazyFunction(checklist_schema)
    version_no = 1


class ChecklistTemplateFactory(DjangoModelFactory):
    class Meta:
        model = ChecklistTemplate

    company = factory.SubFactory(CompanyFactory)
    name = factory.Sequence(lambda n: f"Checklist {n}")
    schema = factory.LazyFunction(checklist_schema)


class DocumentRequestFactory(DjangoModelFactory):
    class Meta:
        model = DocumentRequest

    application = factory.SubFactory(ApplicationFactory, stage="documents")
    snapshot = factory.LazyFunction(checklist_schema)
    due_at = factory.LazyFunction(lambda: timezone.now() + dt.timedelta(days=7))
    state = "sent"
    requested_by = factory.SubFactory(UserFactory)
    cancel_reason = factory.LazyAttribute(lambda o: "Cancelled" if o.state == "cancelled" else "")
    cancelled_at = factory.LazyAttribute(
        lambda o: timezone.now() if o.state == "cancelled" else None
    )


class DocumentSubmissionFactory(DjangoModelFactory):
    class Meta:
        model = DocumentSubmission

    request = factory.SubFactory(DocumentRequestFactory)
    item_id = "qpancard"
    state = "waiting"
