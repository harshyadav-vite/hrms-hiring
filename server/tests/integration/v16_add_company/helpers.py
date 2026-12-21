"""Helpers for the v1.6 add-company integration tests (U43).

Everything that builds state goes through real HTTP (``api(user)``, ``anon_api``); rows that no
endpoint creates for a test (a seeded VDTC, an open application) use the owning apps' factories or
the pipeline builder. Nothing here changes application code.
"""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

from django.apps import apps
from django.utils import timezone

from apps.companies.models import Company
from apps.masters.kinds import KINDS
from apps.masters.models import Location
from apps.messaging.models import EmailTemplate
from apps.messaging.services.templates import seed_templates
from apps.offers import services as offer_services
from apps.stages.models import PipelineStage, StageTemplate, StageTemplateItem

IST = ZoneInfo("Asia/Kolkata")
ADMIN = "/api/v1/admin/companies"
DEMO = {"slug": "demo-co", "code": "DEMOCO", "name": "Demo Co"}
THIRD = {"slug": "third-co", "code": "THIRDCO", "name": "Third Co"}
REASON = {"reason": "U43 lifecycle test"}


def ok(resp, status: int = 200):
    assert resp.status_code == status, f"{resp.status_code}: {resp.content[:400]!r}"
    return resp.json()


def base(slug: str) -> str:
    return f"/api/v1/c/{slug}"


def company_payload(slug: str, code: str, name: str, **over) -> dict:
    body = {
        "name": name,
        "legalName": f"{name} Private Limited",
        "slug": slug,
        "code": code,
        "address": "1 Main Road, Pune",
        "allowedEmailDomains": [f"{slug}.example.com"],
        "allowedOrigins": [f"https://{slug}.example.com"],
    }
    body.update(over)
    return body


def demo_payload(members: list[dict] | None = None) -> dict:
    """The wizard payload that copies everything VDTC has (U41 create API)."""
    copy_all = [{"kind": slug, "mode": "copy", "source": "vdtc"} for slug in KINDS]
    return company_payload(
        DEMO["slug"],
        DEMO["code"],
        DEMO["name"],
        branding={"source": "vdtc"},
        masters=copy_all,
        stages={"mode": "copy", "source": "vdtc"},
        emailTemplates={"mode": "copy", "source": "vdtc"},
        offerTemplates={"mode": "copy", "source": "vdtc"},
        members=members or [],
    )


def seed_vdtc(company: Company) -> dict:
    """VDTC as it is in production: active and inactive rows of every master kind (v1.6 kinds
    included, answer lists with items), a custom stage and stage template, edited email templates
    and the draft offer template."""
    from apps.companies.tests.test_initialisers import _fill

    counts = {slug: len(rows) for slug, rows in _fill(company).items()}
    Location.objects.filter(company=company).update(address="5th Floor, 12 Connaught Place")
    stage = PipelineStage.objects.create(company=company, name="Phone screen")
    template = StageTemplate.objects.create(company=company, name="Standard", is_default=True)
    StageTemplateItem.objects.create(template=template, stage=stage, position=1)
    seed_templates(company)
    edited = EmailTemplate.objects.filter(company=company).first()
    edited.subject = "Edited at VDTC"
    edited.save()
    offer_services.seed_draft_template(company)
    return {"masters": counts}


def active_rows(model, company: Company):
    return model.objects.filter(company=company, status="active")


def dangling_references(company: Company) -> list[str]:
    """Every foreign key of a row owned by ``company`` that points at a row of another company.

    Walks every model that has a ``company`` column and every foreign key from it to a model that
    also has one (the company itself is skipped). Returns ``model.field`` names that break the rule.
    """
    problems: list[str] = []
    for model in apps.get_models():
        columns = {f.name for f in model._meta.concrete_fields}
        if "company" not in columns:
            continue
        for field in model._meta.concrete_fields:
            if not field.is_relation or field.related_model is None or field.name == "company":
                continue
            target = field.related_model
            if target is Company or "company" not in {
                f.name for f in target._meta.concrete_fields
            }:
                continue
            leaks = (
                model.objects.filter(company=company, **{f"{field.name}__isnull": False})
                .exclude(**{f"{field.name}__company": company})
                .exists()
            )
            if leaks:
                problems.append(f"{model._meta.label}.{field.name}")
    return problems


def in_ist(day: dt.date, hour: int, minute: int = 0) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(hour, minute), tzinfo=IST)


def tomorrow_10am() -> dt.datetime:
    today = timezone.localtime(timezone.now(), IST).date()
    return in_ist(today + dt.timedelta(days=1), 10)


def setup_checklist(client, slug: str) -> None:
    """Finish the company set-up checklist over HTTP (domains, mail server, sender, default)."""
    base_url = base(slug)
    domain = f"{slug}.example.com"
    ok(client.put(f"{base_url}/allowed-domains", {"domains": [domain]}, format="json"))
    smtp = {
        "smtp": {
            "host": "smtp.u43.example.com",
            "port": 587,
            "security": "starttls",
            "username": "mailer@u43.example.com",
            "password": "u43-smtp-secret",
        },
        "imap": {
            "host": "imap.u43.example.com",
            "port": 993,
            "security": "ssl",
            "username": "mailer@u43.example.com",
            "password": "u43-imap-secret",
            "sentFolder": "Sent",
        },
    }
    ok(client.put(f"{base_url}/smtp", smtp, format="json"))
    assert ok(client.post(f"{base_url}/smtp/test", format="json"))["ok"] is True
    sender = ok(
        client.post(
            f"{base_url}/senders",
            {"fromName": "Careers", "fromEmail": f"hr@{domain}"},
            format="json",
        ),
        201,
    )
    ok(client.post(f"{base_url}/senders/{sender['id']}/test", format="json"))
    ok(client.post(f"{base_url}/senders/{sender['id']}/default", format="json"))
    assert ok(client.get(f"{base_url}/setup-status"))["complete"] is True


def publish_live_job(api, company, hr, make_user):
    """A set-up company's published job, built through HTTP (the W2 helper); returns (job_id, job)."""
    from apps.masters.models import Department
    from tests.integration.w2.helpers import build_ready_job, publish_ready_job

    department = Department.objects.filter(company=company, status="active").first()
    hm = make_user(company=company, roles=["hiring_manager"], departments=[department])
    recruiter = make_user(company=company, roles=["recruiter"])
    panel = [make_user(company=company, roles=["panel_member"]) for _ in range(2)]
    ids = build_ready_job(
        api, company=company, department=department, hm=hm, hr=hr,
        recruiter=recruiter, panel_users=panel,
    )  # fmt: skip
    publish_ready_job(api, company=company, hr=hr, recruiter=recruiter, job_id=ids["job_id"])
    return ids["job_id"], recruiter


def trusted_browser(client, candidate):
    """An anonymous client holding the candidate's trusted-device cookie (no OTP needed)."""
    from apps.candidates import access

    client.cookies[access.DEVICE_COOKIE] = access.issue_device(candidate.email_hash)
    return client


def status_token(application) -> str:
    from apps.candidates.status_links import status_link_for

    return status_link_for(application).rsplit("/status/", 1)[1]
