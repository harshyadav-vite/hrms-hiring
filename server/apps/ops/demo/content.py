"""What the demo data says: names, texts, form and checklist schemas, and the files (made in code).

Everything here is invented. Candidate emails are on the reserved ``example.com`` domain and phone
numbers are ``+91 90000 0xxxx``; staff emails are ``demo.*`` on each company's own domain.
"""

from __future__ import annotations

import io

from docx import Document as DocxDocument
from pypdf import PdfWriter

# --- companies ---------------------------------------------------------------------------------

COMPANIES = {
    "vdtc": {
        "domain": "vdtc.co.in",
        "sender_name": "VDTC Hiring (demo)",
        "departments": [
            ("AUD", "Audit & Assurance"),
            ("TAX", "Taxation"),
            ("ADM", "Administration"),
        ],
        "locations": [("Delhi Head Office", "DEL"), ("Noida Office", "NOI")],
        "role": "Audit Associate",
        "role_dept": "AUD",
        "jobs": {
            "a": (
                "Audit Associate",
                "Statutory and internal audit assignments for listed and private clients.",
            ),
            "b": ("Tax Consultant", "Direct and indirect tax compliance, notices and assessments."),
            "c": ("Office Coordinator", "Front office, vendors, travel and records."),
        },
        "req_depts": {
            "approved": "AUD", "draft": "TAX", "submitted": "TAX", "returned": "ADM",
            "rehire": "AUD",
        },
        "designation": "Audit Associate",
        "sign": ("Rahul Verma", "Partner, Human Resources"),
    },
    "vite": {
        "domain": "vite.co.in",
        "sender_name": "Vite Hiring (demo)",
        "departments": [
            ("ENG", "Engineering"),
            ("SUP", "Customer Support"),
            ("ADM", "Administration"),
        ],
        "locations": [("Gurugram Office", "GGN"), ("Remote", "REM")],
        "role": "Software Engineer",
        "role_dept": "ENG",
        "jobs": {
            "a": (
                "Software Engineer",
                "Build and maintain web services for finance and compliance teams.",
            ),
            "b": ("Support Executive", "First-line support for customers using our products."),
            "c": ("Admin Assistant", "Office administration, courier and asset tracking."),
        },
        "req_depts": {
            "approved": "ENG", "draft": "SUP", "submitted": "SUP", "returned": "ADM",
            "rehire": "ENG",
        },
        "designation": "Software Engineer",
        "sign": ("Neha Kapoor", "Head, People Operations"),
    },
}

# role key -> (local part, full name, roles, department codes index list, employee number order)
USER_SPECS = (
    ("hr", "Demo HR Admin", ["hr_admin"], ()),
    ("rec", "Demo Recruiter", ["recruiter"], ()),
    ("hm1", "Demo Hiring Manager One", ["hiring_manager"], (0,)),
    ("hm2", "Demo Hiring Manager Two", ["hiring_manager"], (1, 2)),
    ("panel1", "Demo Panel Member One", ["panel_member"], ()),
    ("panel2", "Demo Panel Member Two", ["panel_member"], ()),
)
SHARED_USER = ("both", "Demo Shared User", "vdtc.co.in")  # a member of both companies

# --- people -------------------------------------------------------------------------------------

FIRST = (
    "Aarav", "Diya", "Kabir", "Ananya", "Vihaan", "Ishita", "Arjun", "Meera", "Rohan", "Saanvi",
    "Yash", "Tara", "Dev", "Nisha", "Kunal", "Riya", "Manav", "Pooja", "Sameer", "Kavya",
    "Harsh", "Anika", "Neel", "Sneha", "Tejas", "Divya", "Varun", "Isha", "Aditya", "Mira",
)  # fmt: skip
LAST = (
    "Mehta", "Sharma", "Iyer", "Nair", "Gupta", "Bose", "Reddy", "Kulkarni", "Joshi", "Menon",
    "Chopra", "Pillai", "Desai", "Banerjee", "Malhotra", "Rao", "Kapoor", "Singh", "Verma", "Shah",
)  # fmt: skip


def candidate_identity(number: int) -> tuple[str, str, str]:
    """``(name, email, phone)`` of demo candidate ``number`` (1-based, stable)."""
    name = (
        f"{FIRST[(number - 1) % len(FIRST)]} {LAST[((number - 1) * 7 + number // 5) % len(LAST)]}"
    )
    return name, f"demo.cand{number:03d}@example.com", f"+91 90000 {number:05d}"


# --- application form (default block + 6 questions) ---------------------------------------------

DECLARATION = "I declare that the information I have given is true."


# The highest-qualification choices of the demo form: (id used before U55, label).
QUALIFICATION_CHOICES = (
    ("ochartered", "Chartered Accountant"),
    ("ocainter", "CA Intermediate"),
    ("obcomdegree", "B.Com"),
    ("omcomdegree", "M.Com"),
    ("omasterbiz", "MBA"),
    ("oanyother", "Other"),
)


def qualification_option_ids(schema: dict) -> dict[str, str]:
    """``{label: option id}`` of the qualification question of a published demo form (any age)."""
    for section in schema.get("sections", []):
        for q in section.get("items", []):
            if q.get("id") == "qqualification":
                return {o["label"]: o["id"] for o in q.get("options", [])}
    return {}


def application_schema(
    declaration: str = DECLARATION, qualifications: dict[str, object] | None = None
) -> dict:
    """The demo application form. With ``qualifications`` (label -> id of the company's
    Qualifications rows) the qualification question is filled from that list: option ids come from
    the rows and the question carries ``optionSource`` (U55), exactly as the builder makes it."""
    from apps.forms.engine import default_application_schema
    from apps.forms.option_sources import QUALIFICATIONS_SOURCE_ID, option_id_for

    labels = [label for _, label in QUALIFICATION_CHOICES]
    linked = bool(qualifications) and all(label in (qualifications or {}) for label in labels)
    ids = {
        static: (option_id_for(qualifications[label]) if linked else static)  # type: ignore[index]
        for static, label in QUALIFICATION_CHOICES
    }
    schema = default_application_schema(declaration)
    schema["sections"].append(
        {
            "id": "smoredetails",
            "title": "More about you",
            "items": [
                {
                    "id": "qexperience",
                    "type": "number",
                    "label": "Total work experience (years)",
                    "required": True,
                    "pii": "none",
                    "validation": {"min": 0, "max": 50},
                    "knockout": {"op": "lt", "value": 1, "label": "Less than 1 year of experience"},
                },
                {
                    "id": "qqualification",
                    "type": "dropdown",
                    "label": "Highest qualification",
                    "required": True,
                    "pii": "none",
                    "options": [
                        {"id": ids[s], "label": label} for s, label in QUALIFICATION_CHOICES
                    ],
                    **(
                        {
                            "optionSource": {
                                "type": "qualifications",
                                "id": str(QUALIFICATIONS_SOURCE_ID),
                                "name": "Qualifications",
                            }
                        }
                        if linked
                        else {}
                    ),
                },
                {
                    "id": "qarticle",
                    "type": "short_text",
                    "label": "Where did you complete your articleship?",
                    "required": False,
                    "pii": "none",
                    "conditions": {
                        "all": [
                            {
                                "questionId": "qqualification",
                                "op": "in",
                                "value": [ids["ochartered"], ids["ocainter"]],
                            }
                        ]
                    },
                    "validation": {"maxLength": 150},
                },
                {
                    "id": "qnotice",
                    "type": "number",
                    "label": "Notice period (days)",
                    "required": True,
                    "pii": "none",
                    "validation": {"min": 0, "max": 180},
                },
                {
                    "id": "qexpectedctc",
                    "type": "compensation",
                    "label": "Expected compensation (per annum)",
                    "required": False,
                    "pii": "sensitive_pii",
                },
                {
                    "id": "qwhyjoin",
                    "type": "paragraph",
                    "label": "Why do you want to join us?",
                    "required": False,
                    "pii": "none",
                    "validation": {"maxLength": 600},
                },
            ],
        }
    )
    return schema


def checklist_schema() -> dict:
    return {
        "schemaVersion": 1,
        "kind": "checklist",
        "settings": {"layout": "single"},
        "sections": [
            {
                "id": "sidentity",
                "title": "Identity and qualification",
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
                        "id": "qdegree",
                        "type": "file",
                        "label": "Highest qualification certificate",
                        "required": True,
                        "pii": "pii",
                        "validation": {"accept": ["pdf"], "maxSizeMb": 5},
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


def answers_for(
    number: int,
    *,
    name: str,
    email: str,
    phone: str,
    resume_upload_id: str,
    knockout: bool = False,
    qualification_ids: dict[str, str] | None = None,
) -> dict:
    """The answers one candidate gives on the form above (valid by construction).

    ``qualification_ids`` is ``qualification_option_ids`` of the published form, so the answer
    matches whatever ids that version holds."""
    static, label = QUALIFICATION_CHOICES[number % 6]
    qual = (qualification_ids or {}).get(label, static)
    answers: dict = {
        "qfullname": name,
        "qemail": email,
        "qphone": phone,
        "qresume": [{"uploadId": resume_upload_id}],
        "qdeclaration": True,
        "qexperience": 0 if knockout else 1 + number % 7,
        "qqualification": qual,
        "qnotice": (15, 30, 45, 60, 90)[number % 5],
        "qexpectedctc": {"amount": 300000 + 50000 * (number % 8)},
        "qwhyjoin": "I like the mix of client work and learning that this role offers.",
    }
    if static in ("ochartered", "ocainter"):
        answers["qarticle"] = "A mid-size firm in Delhi"
    return answers


# --- files ---------------------------------------------------------------------------------------


def tiny_pdf(title: str) -> bytes:
    """A one-page blank PDF with a title in its properties (pypdf)."""
    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    writer.add_metadata({"/Title": title, "/Author": "HRMS demo data"})
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def offer_template_docx(company_label: str) -> bytes:
    """A plain offer letter with the merge fields the letters fill. No salary wording (I04)."""
    doc = DocxDocument()
    doc.core_properties.title = f"{company_label} offer letter (demo)"
    doc.core_properties.author = "HRMS demo data"
    doc.add_paragraph("{{ company_name }}").runs[0].bold = True
    doc.add_paragraph("{{ company_address }}")
    doc.add_paragraph("Ref: {{ reference_no }}")
    doc.add_paragraph("Date: {{ offer_date }}")
    doc.add_paragraph("To,")
    doc.add_paragraph("{{ candidate_name }}")
    doc.add_paragraph("Subject: Offer of employment as {{ designation }}")
    doc.add_paragraph("Dear {{ candidate_name }},")
    doc.add_paragraph(
        "We are pleased to offer you the position of {{ designation }} in the {{ department }} "
        "department of {{ company_name }}, based at {{ location }}."
    )
    doc.add_paragraph(
        "Your date of joining will be {{ joining_date }}. Please confirm your acceptance on or "
        "before {{ accept_by }}; after that date this offer lapses."
    )
    doc.add_paragraph("We look forward to welcoming you to the team.")
    doc.add_paragraph("Yours sincerely,")
    doc.add_paragraph("{{ signatory_name }}")
    doc.add_paragraph("{{ signatory_title }}")
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


# --- the applications of a company ----------------------------------------------------------------
# (job key, target). Targets are the steps in ``pipeline.TARGETS``. ``SMALL`` picks the entries
# marked with their index in NORMAL, and still reaches every core stage.

NORMAL_PLAN: tuple[tuple[str, str], ...] = (
    ("a", "applied"),
    ("a", "applied_knockout"),
    ("a", "applied"),
    ("a", "screening"),
    ("a", "screening"),
    ("a", "shortlisted"),
    ("a", "custom"),
    ("a", "interview_awaiting"),
    ("a", "interview_confirmed"),
    ("a", "interview_declined"),
    ("a", "interview_no_show"),
    ("a", "interview_round2"),
    ("a", "documents_sent"),
    ("a", "documents_submitted"),
    ("a", "documents_reupload"),
    ("a", "offer_withdrawn"),
    ("a", "offer_released"),
    ("a", "hired"),
    ("a", "offer_declined"),
    ("a", "rejected_early"),
    ("a", "rejected_interview"),
    ("a", "withdrawn"),
    ("c", "hired"),
    ("c", "rejected_early"),
    ("c", "documents_cancelled"),
    ("c", "applied"),
)
SMALL_INDEXES = (0, 3, 5, 8, 12, 16, 17, 18, 19, 21, 25)
