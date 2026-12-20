"""seed_demo / remove_demo (U29): dev-only guard, stage coverage, numbers, runs twice, and a removal
that leaves everything that is not demo data as it was."""

from __future__ import annotations

import io
import re
from collections import Counter
from pathlib import Path

import pytest
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.accounts.models import CompanyMembership, User
from apps.applications.models import CORE_STAGES, Application
from apps.assessments.models import AssessmentResult
from apps.candidates import selectors as candidate_selectors
from apps.candidates.models import Candidate
from apps.candidates.services import apply as apply_service
from apps.companies.management.commands.seed_companies import seed_companies
from apps.documents.models import DocumentRequest
from apps.forms.engine import validate_schema
from apps.forms.models import FormVersion
from apps.forms.option_sources import QUALIFICATIONS_SOURCE_ID, option_id_for
from apps.interviews.models import Interview, InterviewDecision, NegotiatedSalary
from apps.jobs.models import JobPost
from apps.masters.models import (
    REASON_CATEGORIES,
    AnswerList,
    Department,
    Location,
    Qualification,
    ReasonOption,
    Signatory,
    Skill,
)
from apps.offers import hiring_record, letters
from apps.offers.models import HiringRecord, OfferLetter
from apps.ops.demo import content, marks
from apps.requisitions.models import Requisition
from core.models import Event
from core.sequences import ist_today

pytestmark = [pytest.mark.django_db, pytest.mark.slow]

PASSWORD = "Demo-Pass-Phrase-2026!"
DEMO_DIR = Path(__file__).resolve().parent.parent / "demo"
NUMBER = re.compile(r"^(VDTC|VITE)-[A-Z][A-Z0-9]{1,15}-(\d{4})-\d{4}$")
REQ_NUMBER = re.compile(r"^REQ-(VDTC|VITE)-(\d{4})-\d{4}$")
OFFER_NUMBER = re.compile(r"^(VDTC|VITE)/HR/OL/\d{4}-\d{2}/\d{4}$")


@pytest.fixture
def world(monkeypatch, tmp_path, make_user, django_capture_on_commit_callbacks):
    """Both companies and a technical admin exist (as after seed_companies and
    bootstrap_technical_admin); the 8 second wait and LibreOffice are replaced."""
    monkeypatch.setenv("DEMO_PASSWORD", PASSWORD)
    monkeypatch.setattr(apply_service, "MIN_SECONDS_TO_SUBMIT", 0)

    def convert(data, **_kwargs):
        return content.tiny_pdf("converted")

    monkeypatch.setattr(letters, "docx_to_pdf", convert)
    monkeypatch.setattr(hiring_record, "docx_to_pdf", convert)
    seed_companies()
    admin = make_user("tech@vite.co.in", is_technical_admin=True)

    class World:
        logins = tmp_path / "demo-logins.txt"

        def seed(self, *args):
            out = io.StringIO()
            with django_capture_on_commit_callbacks(execute=True):
                call_command("seed_demo", *args, f"--logins-file={self.logins}", stdout=out)
            return out.getvalue()

        def remove(self):
            out = io.StringIO()
            with django_capture_on_commit_callbacks(execute=True):
                call_command("remove_demo", stdout=out)
            return out.getvalue()

    World.admin = admin
    return World()


def counts() -> dict:
    return {
        model.__name__: model.objects.count()
        for model in (
            User, CompanyMembership, Department, Requisition, JobPost, Candidate, Application,
            Interview, InterviewDecision, NegotiatedSalary, AssessmentResult, DocumentRequest,
            OfferLetter, HiringRecord, Skill, Qualification, ReasonOption, Signatory, AnswerList,
        )
    }  # fmt: skip


# --- the guard -------------------------------------------------------------------------------------


def test_refused_in_production(world, settings):
    for name, value in (("ENVIRONMENT", "prod"), ("IS_PROD", True)):
        settings.ENVIRONMENT, settings.IS_PROD = "dev", False
        setattr(settings, name, value)
        with pytest.raises(CommandError, match=r"Demo data is dev-only \(L03\)"):
            call_command("seed_demo")
        with pytest.raises(CommandError, match=r"Demo data is dev-only \(L03\)"):
            call_command("remove_demo")
    assert not User.objects.filter(email__startswith="demo.").exists()
    assert not Event.objects.filter(event_type=marks.CREATED).exists()


def test_refused_without_a_password(world, monkeypatch):
    monkeypatch.delenv("DEMO_PASSWORD")
    with pytest.raises(CommandError, match="DEMO_PASSWORD"):
        call_command("seed_demo", "--size=small")
    assert not User.objects.filter(email__startswith="demo.").exists()


def test_needs_the_technical_admin_and_the_companies(monkeypatch, db):
    monkeypatch.setenv("DEMO_PASSWORD", PASSWORD)
    with pytest.raises(CommandError, match="technical admin"):
        call_command("seed_demo", "--size=small")


def test_demo_code_never_writes_another_apps_rows_directly():
    """Every row is made through a service: no raw creates or queryset writes in the package."""
    banned = (".objects.create(", "bulk_create(", "get_or_create(", "update_or_create(", ".update(")
    offenders = [
        f"{path.name}: {token}"
        for path in DEMO_DIR.glob("*.py")
        for token in banned
        if token in path.read_text(encoding="utf-8")
    ]
    assert offenders == []


# --- seed, coverage, numbers -------------------------------------------------------------------------


def test_small_seed_covers_every_stage_and_follows_the_number_rules(world):
    output = world.seed("--size=small")
    assert "== vdtc" in output and "== vite" in output

    stages = set(Application.objects.values_list("stage", flat=True))
    assert set(CORE_STAGES) <= stages
    year = ist_today().year
    for number in Application.objects.values_list("number", flat=True):
        match = NUMBER.match(number)
        assert match and int(match.group(2)) == year
    for number in (
        Requisition.objects.exclude(number__isnull=True)
        .exclude(number="")
        .values_list("number", flat=True)
    ):
        match = REQ_NUMBER.match(number)
        assert match and int(match.group(2)) == year
    letters_made = list(OfferLetter.objects.values_list("reference_no", flat=True))
    assert letters_made and all(OFFER_NUMBER.match(n) for n in letters_made)

    # V1.6 masters: skills, qualifications, a pick-list for every reason category, two
    # signatories and venue addresses, for each company
    for slug in ("vdtc", "vite"):
        assert Skill.objects.filter(company__slug=slug).count() >= 30
        assert Qualification.objects.filter(
            company__slug=slug, name="Chartered Accountant"
        ).exists()
        categories = set(
            ReasonOption.objects.filter(company__slug=slug).values_list("category", flat=True)
        )
        assert categories == {value for value, _ in REASON_CATEGORIES}
        assert Signatory.objects.filter(company__slug=slug).count() == 2
        assert Location.objects.filter(company__slug=slug).exclude(address="").exists()
    assert Skill.objects.filter(company__slug="vdtc", name="MS Excel").exists()  # on the demo jobs

    # form answer lists (U55): two pick-lists with items, and the demo form's qualification
    # question filled from the Qualifications list (ids derived from the rows, source recorded)
    for slug in ("vdtc", "vite"):
        notice = AnswerList.objects.get(company__slug=slug, name="Notice period")
        assert [i.label for i in notice.items.all()] == [
            "Immediate", "15 days", "30 days", "60 days", "90 days"
        ]  # fmt: skip
        assert (
            AnswerList.objects.get(company__slug=slug, name="Total experience").items.count() == 5
        )
        version = FormVersion.objects.filter(form__job_post__company__slug=slug).first()
        question = next(
            q
            for sec in version.schema["sections"]
            for q in sec["items"]
            if q["id"] == "qqualification"
        )
        assert question["optionSource"] == {
            "type": "qualifications",
            "id": str(QUALIFICATIONS_SOURCE_ID),
            "name": "Qualifications",
        }
        rows = {q.name: q.pk for q in Qualification.objects.filter(company__slug=slug)}
        assert {o["label"]: o["id"] for o in question["options"]} == {
            o["label"]: option_id_for(rows[o["label"]]) for o in question["options"]
        }
        assert validate_schema(version.schema, kind="application") == []
        answered = set(
            Application.objects.filter(job_post__company__slug=slug).values_list(
                "form_version_id", flat=True
            )
        )
        assert answered  # applications were submitted against these ids (answers validated)

    # people: demo.* on the company domain, DEMO-nnn ids, working logins, one user in both companies
    users = User.objects.filter(email__startswith="demo.")
    assert users.count() == 13
    assert all(u.employee_id.startswith("DEMO-") and not u.must_change_password for u in users)
    assert all(u.check_password(PASSWORD) for u in users)
    for email in users.values_list("email", flat=True):
        assert email.rsplit("@", 1)[1] in ("vdtc.co.in", "vite.co.in")
    shared = User.objects.get(email="demo.both@vdtc.co.in")
    assert CompanyMembership.objects.filter(user=shared, status="active").count() == 2

    # candidates: reserved domain, +91 90000 phones
    people = Candidate.objects.filter(email__startswith="demo.cand")
    assert people.count() >= 10
    assert all(c.email.endswith("@example.com") for c in people)
    assert all(c.phone.startswith("+9190000") for c in people)

    # three posts a company: published, in review, closed; one hired application has its record
    for slug in ("vdtc", "vite"):
        assert set(JobPost.objects.filter(company__slug=slug).values_list("state", flat=True)) == {
            "published", "in_review", "closed",
        }  # fmt: skip
        assert Requisition.objects.filter(company__slug=slug).count() == 5
    assert HiringRecord.objects.count() >= 2
    assert OfferLetter.objects.filter(state="accepted").count() >= 2
    assert OfferLetter.objects.filter(state="declined").exists()
    assert Interview.objects.exists() and InterviewDecision.objects.exists()
    assert NegotiatedSalary.objects.count() >= 2

    # every top-level row is traceable through its marker event
    for app in Application.objects.all():
        assert app.pk in marks.created_ids("applications.application")
    assert marks.created_ids("jobs.jobpost") == set(JobPost.objects.values_list("pk", flat=True))

    # mail never leaves: only the file/in-memory transport, only demo and example.com addresses
    recipients = {addr for m in mail.outbox for addr in m.to}
    assert recipients
    assert all(
        a.rsplit("@", 1)[1] in ("example.com", "vdtc.co.in", "vite.co.in") for a in recipients
    )

    # the logins file has every demo user and is not echoed in the output
    text = world.logins.read_text(encoding="utf-8")
    assert "demo.hr@vdtc.co.in" in text and "demo.hm1@vite.co.in" in text
    assert PASSWORD not in output


def test_demo_job_texts_are_clean_rich_text(world, anon_api):
    from core.html_sanitizer import sanitize_job_text

    world.seed("--size=small")
    jobs = list(JobPost.objects.filter(state="published")) or list(JobPost.objects.all())
    assert jobs
    for job in jobs:
        for text in (job.description, job.responsibilities, job.requirements):
            if text:
                assert text.startswith("<") and sanitize_job_text(text) == text
        if job.description:
            assert "<ul>" in job.responsibilities and "<strong>" in job.description


def test_the_normal_size_makes_about_twenty_five_applications_with_every_state(world):
    world.seed("--size=normal", "--company=vdtc")
    apps = Application.objects.filter(company__slug="vdtc")
    assert 24 <= apps.count() <= 28
    stages = Counter(apps.values_list("stage", flat=True))
    assert set(CORE_STAGES) <= set(stages)
    assert any(s.startswith("custom:") for s in stages)  # a custom sub-stage
    assert any(a.knockout_flags for a in apps)  # a knockout flag (F11)
    # interviews awaiting, confirmed, declined, no-show
    assert Interview.objects.filter(candidate_response="awaiting").exists()
    assert Interview.objects.filter(candidate_response="confirmed").exists()
    assert Interview.objects.filter(candidate_response="declined").exists()
    assert Interview.objects.filter(attendance="absent").exists()
    # document requests in every state, offers in every state
    assert set(DocumentRequest.objects.values_list("state", flat=True)) == {
        "sent", "submitted", "sent_back", "verified", "cancelled",
    }  # fmt: skip
    assert set(OfferLetter.objects.values_list("state", flat=True)) == {
        "released", "accepted", "declined", "withdrawn", "superseded",
    }  # fmt: skip
    assert NegotiatedSalary.objects.count() == 1  # one negotiated salary (job a's hire)
    assert HiringRecord.objects.count() == OfferLetter.objects.filter(state="accepted").count()


# --- runs twice, remove, seed again ----------------------------------------------------------------------


def test_runs_twice_then_remove_touches_only_demo_data_then_seed_again(world, make_user, anon_api):
    from apps.companies.models import Company

    company = Company.objects.get(slug="vdtc")
    real_user = make_user("real.person@vdtc.co.in", company=company, roles=["hr_admin"])
    real_dept = Department.objects.create(company=company, name="Legal", code="LEG")

    world.seed("--size=small")
    before = counts()
    created_events = Event.objects.filter(event_type=marks.CREATED).count()

    second = world.seed("--size=small")  # runs twice: nothing new
    assert counts() == before
    assert Event.objects.filter(event_type=marks.CREATED).count() == created_events
    assert second.strip().splitlines()[-2].startswith("created 0, existing")

    log_before = Event.objects.count()
    report = world.remove()
    assert "Removed" in report
    assert Event.objects.count() > log_before  # the trail is kept and grows
    assert Event.objects.filter(event_type=marks.CREATED).count() == created_events

    # nothing is deleted
    assert counts() == before
    # non-demo rows are exactly as they were
    real_user.refresh_from_db()
    real_dept.refresh_from_db()
    assert real_user.status == "active" and real_dept.status == "active"
    assert CompanyMembership.objects.filter(user=real_user, status="active").exists()
    # demo users cannot sign in, demo jobs are not on the careers page, applications are closed
    for user in User.objects.filter(email__startswith="demo."):
        assert user.status == "inactive"
        resp = anon_api.post(
            "/api/v1/auth/login", {"email": user.email, "password": PASSWORD}, format="json"
        )
        assert resp.status_code >= 400 and "accessToken" not in resp.json()
    assert all(j.state == "archived" for j in JobPost.objects.all())
    for model in (
        Skill,
        Qualification,
        ReasonOption,
        Signatory,
        AnswerList,
    ):  # switched off, not deleted
        assert not model.objects.filter(status="active").exists()
    assert not any(candidate_selectors.job_accepting(j) for j in JobPost.objects.all())
    assert not Application.objects.filter(is_open=True).exists()

    # a second remove finds nothing left to do
    assert "Removed 0 demo rows" in world.remove()

    # seed again works: a new generation of requisitions and jobs, users brought back
    world.seed("--size=small", "--company=vdtc")
    assert User.objects.get(email="demo.hr@vdtc.co.in").status == "active"
    assert Skill.objects.filter(company__slug="vdtc", status="active").count() >= 30
    assert Signatory.objects.filter(company__slug="vdtc", status="active").count() == 2
    assert JobPost.objects.filter(company__slug="vdtc", state="published").count() == 1
    assert Requisition.objects.filter(company__slug="vdtc").count() == 10  # 5 old + 5 new
    again = counts()
    third = world.seed("--size=small", "--company=vdtc")
    assert counts() == again
    assert "created 0" in third
