"""Factories for applications and their satellites.

``ApplicationFactory(stage="interview")`` builds a consistent row (``is_open``, ``dedupe_key``,
``stage_before_rejection`` and ``withdrawn_at`` follow the stage) *without* going through
``move_stage``, so tests can start at any stage. Tests of the machine itself use
``create_application`` / ``move_stage``.
"""

from __future__ import annotations

import factory
import pytest
from django.utils import timezone
from factory.django import DjangoModelFactory

from apps.applications.models import (
    CLOSED_STAGES,
    Answer,
    Application,
    ApplicationTag,
    Note,
    StageMove,
    Tag,
)
from apps.candidates.factories import CandidateFactory
from apps.forms.factories import ensure_form_version
from apps.jobs.factories import JobPostFactory
from apps.requisitions.factories import CompanyFactory, UserFactory
from core.crypto import new_token, token_hash


@pytest.fixture(scope="session", autouse=True)
def _allow_truncate_for_test_flushes(django_db_setup, django_db_blocker):
    """The protected tables (append-only, immutable) refuse TRUNCATE unless the session sets
    ``hrms.allow_truncate``; pytest-django flushes with TRUNCATE after ``transaction=True`` tests.
    Only the test connection is told, never production."""
    from django.db import connection

    db_name = connection.settings_dict["NAME"]
    if not str(db_name).startswith("test_"):
        # Never weaken the guard on a real database (dev/prod): it once hit a dev DB (hrms_u17).
        yield
        return
    with django_db_blocker.unblock(), connection.cursor() as cursor:
        cursor.execute("SET hrms.allow_truncate = 'on'")  # this session
        name = connection.ops.quote_name(db_name)
        cursor.execute(f"ALTER DATABASE {name} SET hrms.allow_truncate = 'on'")  # later sessions
    yield


@pytest.fixture
def full_pipeline(db):
    """``full_pipeline(stage="applied", *, company=None, job=None, panel_size=2)``: a company, a job
    with form, test set, checklist, offer template and panel, and an application at ``stage`` with
    the records that stage implies. ``full_pipeline.every_stage(company=None)`` builds one job with
    an application at every stage. See ``apps.applications.pipeline.build_full_pipeline``."""
    from apps.applications.pipeline import build_every_stage, build_full_pipeline

    def build(*args, **kwargs):
        return build_full_pipeline(*args, **kwargs)

    build.every_stage = build_every_stage
    return build


class ApplicationFactory(DjangoModelFactory):
    class Meta:
        model = Application
        skip_postgeneration_save = True

    job_post = factory.SubFactory(JobPostFactory, state="published")
    company = factory.SelfAttribute("job_post.company")
    candidate = factory.SubFactory(CandidateFactory)
    form_version = factory.LazyAttribute(lambda o: ensure_form_version(o.job_post))
    number = factory.Sequence(lambda n: f"TEST-DEPT-2026-{n + 1:04d}")
    stage = "applied"
    stage_before_rejection = factory.LazyAttribute(
        lambda o: "screening" if o.stage == "rejected" else ""
    )
    is_open = factory.LazyAttribute(lambda o: o.stage not in CLOSED_STAGES)
    dedupe_key = factory.LazyAttribute(
        lambda o: o.candidate.pk if o.job_post.one_application_per_email else None
    )
    status_token_hash = factory.LazyFunction(lambda: token_hash(new_token()))
    submitted_at = factory.LazyFunction(timezone.now)
    declaration_at = factory.LazyFunction(timezone.now)
    withdrawn_at = factory.LazyAttribute(
        lambda o: timezone.now() if o.stage == "withdrawn" else None
    )


class AnswerFactory(DjangoModelFactory):
    class Meta:
        model = Answer

    application = factory.SubFactory(ApplicationFactory)
    question_id = factory.Sequence(lambda n: f"qtest{n:04d}")
    value = "An answer"


class StageMoveFactory(DjangoModelFactory):
    class Meta:
        model = StageMove

    application = factory.SubFactory(ApplicationFactory)
    from_stage = "applied"
    to_stage = "screening"
    source = "manual"
    actor = factory.SubFactory(UserFactory)


class NoteFactory(DjangoModelFactory):
    class Meta:
        model = Note

    application = factory.SubFactory(ApplicationFactory)
    body = "Spoke to the candidate; strong on audit."
    author = factory.SubFactory(UserFactory)


class TagFactory(DjangoModelFactory):
    class Meta:
        model = Tag

    company = factory.SubFactory(CompanyFactory)
    name = factory.Sequence(lambda n: f"tag-{n}")


class ApplicationTagFactory(DjangoModelFactory):
    class Meta:
        model = ApplicationTag

    application = factory.SubFactory(ApplicationFactory)
    tag = factory.SubFactory(TagFactory, company=factory.SelfAttribute("..application.company"))
