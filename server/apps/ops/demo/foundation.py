"""Company-level demo data: mail set-up, masters, people, a custom stage, requisitions, the offer
letter template. Every write goes through the owning app's service; each new top-level row gets an
``ops.demo.created`` marker (``marks``)."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from django.core.management.base import CommandError
from django.db.models import Q

from apps.accounts.models import CompanyMembership, User
from apps.accounts.services import passwords
from apps.accounts.services.users import create_user, reactivate_user, set_companies
from apps.companies.models import Company, SenderAddress, SmtpConfig
from apps.companies.services import senders as sender_service
from apps.companies.services import smtp_config
from apps.companies.services.setup import compute_status
from apps.jobs.models import RehireDefaults
from apps.masters import services as masters
from apps.masters.kinds import KINDS
from apps.masters.models import Department, Location, RejectionReason
from apps.masters.services import update as update_master
from apps.offers import services as offer_services
from apps.offers.models import OfferTemplate
from apps.ops.demo import content, marks
from apps.ops.demo.tally import Tally
from apps.requisitions.models import Requisition
from apps.requisitions.services.approve_requisition import approve_requisition
from apps.requisitions.services.create_requisition import create_requisition
from apps.requisitions.services.return_requisition import return_requisition
from apps.requisitions.services.submit_requisition import submit_requisition
from apps.stages.models import PipelineStage, StageTemplate
from apps.stages.services import stages as stage_service
from apps.stages.services import templates as template_service
from core.sequences import ist_today
from core.tenancy import build_context

DEMO_REASON = "Demo data removed (remove_demo)."
CUSTOM_STAGE_NAME = "Telephone screen"
REJECTION_REASONS = (
    "Not a fit for the role",
    "Experience too low",
    "Compensation expectation too high",
)
TEMPLATE_NAME = "Demo offer letter"

# --- V1.6 masters (U44): skills, qualifications, reason lists, signatories, venue addresses ---
DEMO_SKILLS = (
    "Communication", "Attention to detail", "MS Excel", "Tally", "GST compliance",
    "Income tax", "TDS", "Statutory audit", "Internal audit", "Financial reporting",
    "Accounting standards", "Bookkeeping", "Bank reconciliation", "Payroll", "MS Word",
    "MS PowerPoint", "Email etiquette", "Time management", "Teamwork", "Problem solving",
    "Data analysis", "SQL", "Python", "JavaScript", "React", "Customer service",
    "Documentation", "Research", "Negotiation", "Presentation skills",
)  # fmt: skip
DEMO_QUALIFICATIONS = (
    "Chartered Accountant", "CA Intermediate", "B.Com", "M.Com", "MBA", "B.Tech", "Other",
)  # fmt: skip
DEMO_ANSWER_LISTS = {  # name -> (description, items): pick-lists a form question can be filled from
    "Notice period": (
        "How soon a candidate can join",
        ("Immediate", "15 days", "30 days", "60 days", "90 days"),
    ),
    "Total experience": (
        "Years of work experience, in bands",
        ("Fresher", "0-1 years", "1-3 years", "3-5 years", "5+ years"),
    ),
}
DEMO_REASONS = {
    "offer_decline": (
        "Accepted another offer", "Compensation is lower than expected",
        "Location or commute", "Personal reasons", "Other",
    ),
    "offer_withdraw": (
        "Position no longer available", "Candidate could not be reached",
        "Background check not cleared", "Budget changed",
    ),
    "offer_revise": ("Compensation revised", "Joining date changed", "Designation changed"),
    "candidate_withdraw": (
        "Accepted another job", "No longer interested", "Personal reasons", "Applied by mistake",
    ),
    "document_reupload": (
        "Document is not readable", "Wrong document uploaded", "Document has expired",
        "Pages are missing",
    ),
    "interview_cancel": (
        "Panel member unavailable", "Position put on hold", "Candidate withdrew",
    ),
    "interview_postpone": (
        "Panel member unavailable", "Candidate requested a new time", "Venue not available",
    ),
    "interview_cant_attend": (
        "Clash with another commitment", "Unwell", "Travel problem", "Personal emergency",
    ),
}  # fmt: skip
DEMO_ADDRESSES = {  # location code -> venue address (fictional)
    "DEL": "5th Floor, 12 Connaught Place, New Delhi 110001",
    "NOI": "Tower B, Sector 62, Noida 201301",
    "GGN": "Level 8, Cyber Park, Sector 43, Gurugram 122002",
    "REM": "",
}
DEMO_SECOND_SIGNATORY = {"vdtc": ("Priya Nair", "Associate Partner, Audit"),
                         "vite": ("Karan Mehta", "Director, Engineering")}  # fmt: skip


@dataclass
class CompanyBundle:
    company: Company
    cfg: dict
    tech: User
    ctx_tech: object = None
    users: dict[str, User] = field(default_factory=dict)
    departments: dict[str, Department] = field(default_factory=dict)
    locations: list[Location] = field(default_factory=list)
    reasons: list[RejectionReason] = field(default_factory=list)
    custom_stage: PipelineStage | None = None
    requisitions: dict[str, Requisition] = field(default_factory=dict)
    template: OfferTemplate | None = None

    @property
    def slug(self) -> str:
        return self.company.slug

    def ctx(self, role: str):
        return build_context(self.users[role], self.company, source="system")


class _Upload:
    """What a services expects of an uploaded file: ``name``, ``size`` and ``read``."""

    def __init__(self, name: str, data: bytes) -> None:
        self.name, self.size, self._data = name, len(data), data

    def read(self, n: int = -1) -> bytes:
        return self._data if n < 0 else self._data[:n]


def make_upload(name: str, data: bytes) -> _Upload:
    return _Upload(name, data)


# --- mail set-up (needed to send, schedule and publish) -------------------------------------------


def ensure_mail_setup(c: CompanyBundle, tally: Tally) -> None:
    """Company set-up needs a passing SMTP/IMAP Test, an allowed domain and a tested default
    sender. A company that is already complete is left alone. Otherwise a demo mail server entry
    and a demo sender are saved through the company services and "tested" without any network
    (``guard.demo_runtime``); mail goes to the file transport."""
    if compute_status(c.company)["complete"]:
        tally.existing(c.slug, "mail setup")
        return
    ctx = c.ctx_tech
    if not SmtpConfig.objects.filter(company=c.company).exists():
        config = smtp_config.save_smtp_config(
            ctx=ctx,
            data={
                "smtp": {
                    "host": "smtp.example.com",
                    "port": 587,
                    "security": SmtpConfig.SECURITY_STARTTLS,
                    "username": "demo",
                    "password": "demo-not-a-real-password",
                },
                "imap": {
                    "host": "imap.example.com",
                    "port": 993,
                    "security": SmtpConfig.SECURITY_SSL,
                    "sent_folder": "Sent",
                    "username": "demo",
                    "password": "demo-not-a-real-password",
                },
            },
        )
        marks.mark_created(config, company=c.company, key="smtp")
        tally.created(c.slug, "mail server")
    if not SmtpConfig.objects.filter(company=c.company, last_test_ok=True).exists():
        smtp_config.run_test(ctx=ctx)
    email = f"demo.hiring@{c.cfg['domain']}"
    sender = SenderAddress.objects.filter(company=c.company, from_email=email).first()
    if sender is None:
        sender = sender_service.create_sender(
            ctx=ctx, data={"from_email": email, "from_name": c.cfg["sender_name"]}
        )
        marks.mark_created(sender, company=c.company, key="sender")
        tally.created(c.slug, "sender")
    elif sender.status != SenderAddress.STATUS_ACTIVE:
        sender = sender_service.activate(ctx=ctx, sender_id=sender.pk)
        marks.mark_created(sender, company=c.company, key="sender")
    if sender.last_test_ok is not True:
        sender_service.run_test(ctx=ctx, sender_id=sender.pk)
    sender.refresh_from_db()
    if not sender.is_default:
        sender_service.set_default(ctx=ctx, sender_id=sender.pk)


# --- masters ---


def _ensure_master(
    c: CompanyBundle, kind_slug: str, data: dict, lookup: Q, tally: Tally, what: str
):
    kind = KINDS[kind_slug]
    row = kind.model.objects.filter(Q(company=c.company) & lookup).first()
    if row is None:
        row = masters.create(c.ctx_tech, kind, data)
        marks.mark_created(row, company=c.company, key=f"{kind_slug}:{data.get(kind.label_field)}")
        tally.created(c.slug, what)
    elif row.status != "active":
        if marks.is_demo(row):
            row = masters.activate(c.ctx_tech, kind, row.pk)
            marks.mark_created(row, company=c.company, key=f"{kind_slug}:revived")
            tally.created(c.slug, what)
        else:
            tally.existing(c.slug, what)
    else:
        tally.existing(c.slug, what)
    return row


def ensure_masters(c: CompanyBundle, tally: Tally) -> None:
    for code, name in c.cfg["departments"]:
        c.departments[code] = _ensure_master(
            c, "departments", {"name": name, "code": code}, Q(code=code), tally, "departments"
        )
    for name, code in c.cfg["locations"]:
        c.locations.append(
            _ensure_master(
                c,
                "locations",
                {"name": name, "code": code, "address": DEMO_ADDRESSES.get(code, "")},
                Q(name__iexact=name),
                tally,
                "locations",
            )
        )
    for label in REJECTION_REASONS:
        c.reasons.append(
            _ensure_master(
                c,
                "rejection-reasons",
                {"label": label},
                Q(label__iexact=label),
                tally,
                "rejection reasons",
            )
        )


def _ensure_location_address(c: CompanyBundle, loc: Location) -> None:
    """Fill a missing venue address on a demo location (an older demo run made it without)."""
    address = DEMO_ADDRESSES.get(loc.code, "")
    if address and not loc.address and marks.is_demo(loc):
        update_master(c.ctx_tech, KINDS["locations"], loc.pk, {"address": address})


def ensure_v16_masters(c: CompanyBundle, tally: Tally) -> None:
    """Skills, qualifications, one pick-list per reason category, two signatories."""
    for name in DEMO_SKILLS:
        _ensure_master(c, "skills", {"name": name}, Q(name__iexact=name), tally, "skills")
    for name in DEMO_QUALIFICATIONS:
        _ensure_master(
            c, "qualifications", {"name": name}, Q(name__iexact=name), tally, "qualifications"
        )
    for name, (description, labels) in DEMO_ANSWER_LISTS.items():
        row = _ensure_master(
            c,
            "answer-lists",
            {"name": name, "description": description},
            Q(name__iexact=name),
            tally,
            "answer lists",
        )
        if marks.is_demo(row) and not row.items.exists():
            masters.replace_items(
                c.ctx_tech, KINDS["answer-lists"], row.pk, [{"label": x} for x in labels]
            )
    for category, labels in DEMO_REASONS.items():
        for position, label in enumerate(labels, start=1):
            _ensure_master(
                c,
                "reasons",
                {"label": label, "category": category, "position": position},
                Q(category=category, label__iexact=label),
                tally,
                "reason options",
            )
    people = [c.cfg["sign"], DEMO_SECOND_SIGNATORY[c.slug]]
    for name, title in people:
        _ensure_master(
            c, "signatories", {"name": name, "title": title}, Q(name__iexact=name), tally,
            "signatories",
        )  # fmt: skip
    for loc in c.locations:
        _ensure_location_address(c, loc)


# --- people ---


def _demo_password() -> str:
    from core.env import env_optional

    value = env_optional("DEMO_PASSWORD")
    if not value:
        raise CommandError("DEMO_PASSWORD is not set. Put it in the dev .env (never commit it).")
    return value


def _membership_items(user: User, extra: dict | None = None) -> list[dict]:
    """Every active membership of ``user`` (set_companies replaces the set), plus ``extra``."""
    items = []
    for m in (
        CompanyMembership.objects.filter(user=user, status="active")
        .select_related("company")
        .prefetch_related("departments")
    ):
        items.append(
            {
                "slug": m.company.slug,
                "roles": list(m.roles),
                "department_ids": [d.pk for d in m.departments.all()],
                "is_default": m.is_default,
            }
        )
    if extra is not None and all(i["slug"] != extra["slug"] for i in items):
        items.append(extra)
    if items and not any(i["is_default"] for i in items):
        items[0]["is_default"] = True
    return items


def ensure_user(
    c: CompanyBundle,
    tally: Tally,
    *,
    email: str,
    full_name: str,
    roles: list[str],
    dept_codes: list[str],
    employee_id: str,
    default_company: bool = True,
) -> User:
    password = _demo_password()
    wanted = {
        "slug": c.slug,
        "roles": roles,
        "department_ids": [c.departments[code].pk for code in dept_codes],
        "is_default": default_company,
    }
    user = User.objects.filter(email=email).first()
    if user is None:
        user = create_user(
            full_name=full_name,
            email=email,
            employee_id=employee_id,
            initial_password=password,
            companies=[wanted],
            actor=c.tech,
            source="system",
        )
        passwords._set_password(user, password, must_change=False)  # demo logins work at once
        marks.mark_created(user, company=c.company, key=email)
        tally.created(c.slug, "users")
        return user
    if not marks.is_demo(user):
        raise CommandError(f"{email} already exists and is not demo data; nothing was changed.")
    changed = False
    if user.status != User.STATUS_ACTIVE:
        user = reactivate_user(user, actor=c.tech)
        marks.mark_created(user, company=c.company, key=f"{email}:revived")
        changed = True
    if not CompanyMembership.objects.filter(user=user, company=c.company, status="active").exists():
        set_companies(user, _membership_items(user, wanted), actor=c.tech, source="system")
        changed = True
    (tally.created if changed else tally.existing)(c.slug, "users")
    return user


def ensure_users(c: CompanyBundle, tally: Tally, company_index: int) -> None:
    domain = c.cfg["domain"]
    codes = [code for code, _name in c.cfg["departments"]]
    for index, (key, name, roles, dept_idx) in enumerate(content.USER_SPECS):
        c.users[key] = ensure_user(
            c,
            tally,
            email=f"demo.{key}@{domain}",
            full_name=name,
            roles=roles,
            dept_codes=[codes[i] for i in dept_idx],
            employee_id=f"DEMO-{company_index * len(content.USER_SPECS) + index + 1:03d}",
        )
    both_key, both_name, both_domain = content.SHARED_USER
    c.users[both_key] = ensure_user(
        c,
        tally,
        email=f"demo.{both_key}@{both_domain}",
        full_name=both_name,
        roles=["recruiter"],
        dept_codes=[],
        employee_id=f"DEMO-{2 * len(content.USER_SPECS) + 1:03d}",
        default_company=(c.slug == "vdtc"),
    )


# --- custom stage ---


def ensure_custom_stage(c: CompanyBundle, tally: Tally) -> None:
    ctx = c.ctx("hr")
    stage = PipelineStage.objects.filter(company=c.company, name__iexact=CUSTOM_STAGE_NAME).first()
    if stage is None:
        stage = stage_service.create_stage(
            ctx, {"name": CUSTOM_STAGE_NAME, "candidate_label": "Under review"}
        )
        marks.mark_created(stage, company=c.company, key=CUSTOM_STAGE_NAME)
        tally.created(c.slug, "custom stages")
    elif not stage.active and marks.is_demo(stage):
        stage = stage_service.activate_stage(ctx, stage.pk)
        marks.mark_created(stage, company=c.company, key=f"{CUSTOM_STAGE_NAME}:revived")
        tally.created(c.slug, "custom stages")
    else:
        tally.existing(c.slug, "custom stages")
    c.custom_stage = stage
    if not StageTemplate.objects.filter(company=c.company, is_default=True).exists():
        # Without a default pipeline a custom stage cannot be used on any job.
        template = template_service.create_template(
            ctx,
            {
                "name": "Demo pipeline",
                "entries": ["applied", "screening", f"custom:{stage.pk}", "shortlisted"],
                "is_default": True,
            },
        )
        marks.mark_created(template, company=c.company, key="stage template")
        tally.created(c.slug, "stage templates")


# --- requisitions ---


def _requisition_data(c: CompanyBundle, key: str, dept: Department, marker: str) -> dict:
    base = {
        "department": dept.pk,
        "role_title": c.cfg["role"] if key == "approved" else f"{dept.name} role ({key})",
        "openings": 6 if key == "approved" else 1,
        "reason": Requisition.REASON_NEW_ROLE,
        "grade": "L2",
        "budget_min": 400000,
        "budget_max": 800000,
        "target_joining": ist_today() + dt.timedelta(days=60),
        "justification": f"{marker} Demo requisition ({key}): growth in client work.",
    }
    if key == "returned":
        return {
            **base,
            "reason": Requisition.REASON_REPLACEMENT,
            "replacing_whom": "A colleague who is leaving",
            "justification": f"{marker} Demo requisition (returned): replacement for a leaver.",
        }
    if key == "rehire":
        return {
            **base,
            "openings": 1,
            "reason": Requisition.REASON_REHIRE,
            "former_employee_name": "Asha Rao",
            "former_employee_id": "E0042",
            "justification": f"{marker} Demo requisition (rehire): a former colleague returns.",
        }
    return base


REQUISITION_FLOW = {
    # key -> (raised by, steps after create)
    "draft": ("hm1", ()),
    "submitted": ("hm2", ("submit",)),
    "approved": ("hm1", ("submit", "approve")),
    "returned": ("hm2", ("submit", "return")),
    "rehire": ("hm1", ("submit", "approve")),  # a job made from it gets the rehire defaults
}


def ensure_requisitions(c: CompanyBundle, tally: Tally) -> None:
    gen = marks.generation()
    for key, (raiser, steps) in REQUISITION_FLOW.items():
        marker = f"[demo g{gen} {key}]"
        dept = c.departments[c.cfg["req_depts"][key]]
        req = Requisition.objects.filter(
            company=c.company, justification__startswith=marker
        ).first()
        created = req is None
        if created:
            req = create_requisition(c.ctx(raiser), _requisition_data(c, key, dept, marker))
            marks.mark_created(req, company=c.company, key=f"requisition:{key}")
        for step in steps:  # each step runs only if the requisition is still before it
            req.refresh_from_db()
            if (
                step == "submit"
                and req.state in ("draft", "returned")
                and (created or req.state == "draft")
            ):
                submit_requisition(c.ctx(raiser), req.pk)
            elif step == "approve" and req.state == "submitted":
                approve_requisition(c.ctx("hr"), req.pk, note="Approved for hiring (demo).")
            elif step == "return" and req.state == "submitted":
                return_requisition(
                    c.ctx("hr"), req.pk, comment="Please add the replacement details (demo)."
                )
        req.refresh_from_db()
        c.requisitions[key] = req
        (tally.created if created else tally.existing)(c.slug, "requisitions")


def ensure_rehire_defaults(c: CompanyBundle, tally: Tally) -> None:
    """The Rehire defaults page of a demo company: the standard short form, link only, and the
    company's default pipeline. Skipped when the company already has a defaults row, so an HR
    admin's deliberate choice (even "no form template") is never overwritten. The settings row is
    not a demo row; the "Rehire - short form" template this creates is marked, so demo removal
    reports it among the rows that stay (form templates have no retire path)."""
    from apps.forms.rehire import create_standard_form

    if RehireDefaults.objects.filter(company=c.company).exists():
        tally.existing(c.slug, "rehire defaults")
        return
    row, template_created = create_standard_form(c.ctx("hr"))
    if template_created and row.form_template is not None:
        marks.mark_created(row.form_template, company=c.company, key="rehire short form")
    tally.created(c.slug, "rehire defaults")


# --- the offer letter template ---


def ensure_offer_template(c: CompanyBundle, tally: Tally) -> None:
    template = (
        OfferTemplate.objects.filter(company=c.company, name__iexact=TEMPLATE_NAME)
        .order_by("-version")
        .first()
    )
    if template is None:
        template = offer_services.upload_template(
            ctx=c.ctx("hr"),
            name=TEMPLATE_NAME,
            upload=make_upload(
                "demo-offer-letter.docx", content.offer_template_docx(c.company.name)
            ),
        )
        marks.mark_created(template, company=c.company, key="offer template")
        tally.created(c.slug, "offer templates")
    else:
        tally.existing(c.slug, "offer templates")
    c.template = template
