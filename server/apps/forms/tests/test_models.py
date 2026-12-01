import pytest
from django.db import IntegrityError, connection, transaction

from apps.forms.factories import FormFactory, FormTemplateFactory, FormVersionFactory
from apps.forms.models import FormVersion
from apps.jobs.factories import JobPostFactory
from apps.requisitions.factories import CompanyFactory

pytestmark = pytest.mark.django_db


def test_one_form_per_job_post():
    job = JobPostFactory()
    FormFactory(job_post=job)
    with pytest.raises(IntegrityError), transaction.atomic():
        FormFactory(job_post=job)


def test_version_numbers_are_unique_per_form():
    form = FormFactory()
    FormVersionFactory(form=form, version_no=1)
    with pytest.raises(IntegrityError), transaction.atomic():
        FormVersionFactory(form=form, version_no=1)
    FormVersionFactory(form=FormFactory(), version_no=1)  # another form may also have version 1
    with pytest.raises(IntegrityError), transaction.atomic():
        FormVersionFactory(form=form, version_no=0)


def test_unused_version_can_change_and_be_marked_used():
    version = FormVersionFactory()
    version.schema = {"changed": True}
    version.save()
    version.used = True
    version.save()
    version.refresh_from_db()
    assert version.used and version.schema == {"changed": True}


def test_used_version_is_immutable():
    version = FormVersionFactory(used=True)
    version.schema = {"changed": True}
    with pytest.raises(IntegrityError), transaction.atomic():
        version.save()
    version = FormVersion.objects.get(pk=version.pk)
    version.used = False
    with pytest.raises(IntegrityError), transaction.atomic():
        version.save()
    with pytest.raises(IntegrityError), transaction.atomic():
        version.delete()
    with pytest.raises(IntegrityError), transaction.atomic(), connection.cursor() as cur:
        cur.execute("UPDATE forms_formversion SET version_no = 9 WHERE id = %s", [version.pk])


def test_template_name_is_unique_per_company_and_kind():
    company = CompanyFactory()
    FormTemplateFactory(company=company, name="Standard", kind="application")
    FormTemplateFactory(company=company, name="Standard", kind="checklist")
    FormTemplateFactory(company=CompanyFactory(), name="Standard", kind="application")
    with pytest.raises(IntegrityError), transaction.atomic():
        FormTemplateFactory(company=company, name="Standard", kind="application")
    with pytest.raises(IntegrityError), transaction.atomic():
        FormTemplateFactory(kind="other")
