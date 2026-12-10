import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.applications.factories import ApplicationFactory
from apps.documents.factories import (
    ChecklistTemplateFactory,
    DocumentChecklistFactory,
    DocumentRequestFactory,
    DocumentSubmissionFactory,
)
from apps.jobs.factories import JobPostFactory
from apps.requisitions.factories import CompanyFactory, UserFactory

pytestmark = pytest.mark.django_db


def test_checklist_versions_and_template_names_unique():
    job = JobPostFactory()
    DocumentChecklistFactory(job_post=job, version_no=1)
    with pytest.raises(IntegrityError), transaction.atomic():
        DocumentChecklistFactory(job_post=job, version_no=1)
    company = CompanyFactory()
    ChecklistTemplateFactory(company=company, name="Standard")
    with pytest.raises(IntegrityError), transaction.atomic():
        ChecklistTemplateFactory(company=company, name="Standard")


@pytest.mark.parametrize("state", ["sent", "submitted", "sent_back"])
def test_only_one_open_request_per_application(state):
    app = ApplicationFactory(stage="documents")
    DocumentRequestFactory(application=app, state=state)
    for other in ("sent", "submitted", "sent_back"):
        with pytest.raises(IntegrityError), transaction.atomic():
            DocumentRequestFactory(application=app, state=other)


def test_closed_requests_do_not_block_a_new_one():
    app = ApplicationFactory(stage="documents")
    DocumentRequestFactory(application=app, state="cancelled")
    DocumentRequestFactory(application=app, state="verified", verified_at=timezone.now())
    DocumentRequestFactory(application=app, state="sent")
    # a different application is independent
    DocumentRequestFactory(state="sent")


def test_request_state_checked_and_verified_needs_date():
    with pytest.raises(IntegrityError), transaction.atomic():
        DocumentRequestFactory(state="done")
    with pytest.raises(IntegrityError), transaction.atomic():
        DocumentRequestFactory(state="verified", verified_at=None)


def test_submission_unique_per_item_and_state_rules():
    request = DocumentRequestFactory()
    DocumentSubmissionFactory(request=request, item_id="qpancard")
    with pytest.raises(IntegrityError), transaction.atomic():
        DocumentSubmissionFactory(request=request, item_id="qpancard")
    with pytest.raises(IntegrityError), transaction.atomic():
        DocumentSubmissionFactory(request=request, item_id="q2", state="needs_reupload", reason="")
    with pytest.raises(IntegrityError), transaction.atomic():
        DocumentSubmissionFactory(request=request, item_id="q3", state="verified")
    DocumentSubmissionFactory(
        request=request,
        item_id="q4",
        state="verified",
        verified_at=timezone.now(),
        verified_by=UserFactory(),
    )
    DocumentSubmissionFactory(
        request=request, item_id="q5", state="needs_reupload", reason="Blurred scan"
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        DocumentSubmissionFactory(request=request, item_id="q6", state="weird")


def test_factory_default_checklist_is_accepted_by_the_form_engine():
    from apps.documents.factories import checklist_schema
    from apps.forms import drafts

    stored, _notices = drafts.prepare(checklist_schema(), kind="checklist")
    drafts.require_publishable(stored, kind="checklist")  # raises when an id or rule is rejected
