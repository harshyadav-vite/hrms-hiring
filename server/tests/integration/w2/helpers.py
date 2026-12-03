"""Helpers for the W2 integration tests (U24).

Everything that builds state through HTTP goes through ``api(user)`` so the tests exercise the same
path the screens use. Records that no endpoint can create yet (applications: the apply flow is U20)
are made with the owning apps' factories. Nothing here changes application code.
"""

from __future__ import annotations

import datetime as dt
import io

from django.core.files.uploadedfile import SimpleUploadedFile
from docx import Document as DocxDocument
from pypdf import PdfWriter

DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
CLEAN_LINES = [
    "Dear {{ candidate_name }},",
    "We offer you {{ designation }} in {{ department }} at {{ location }}.",
    "Join on {{ joining_date }}; accept by {{ accept_by }}.",
]
FUTURE = (dt.date.today() + dt.timedelta(days=30)).isoformat()


def docx_bytes(lines: list[str] | None = None) -> bytes:
    doc = DocxDocument()
    for line in lines or CLEAN_LINES:
        doc.add_paragraph(line)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def pdf_bytes(pages: int = 1) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=200)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def base(company) -> str:
    return f"/api/v1/c/{company.slug}"


def requisition_body(department, **over) -> dict:
    payload = {
        "department": str(department.pk),
        "roleTitle": "Audit Associate",
        "grade": "L2",
        "openings": 2,
        "reason": "new_role",
        "justification": "New engagement",
        "budgetMin": 400000,
        "budgetMax": 600000,
        "targetJoining": "2027-02-01",
    }
    payload.update(over)
    return payload


def checklist_item(qid: str = "qaadhaar1", label: str = "Aadhaar") -> dict:
    return {
        "id": qid,
        "type": "file",
        "label": label,
        "required": True,
        "pii": "pii",
        "validation": {"accept": ["pdf", "jpg"], "maxSizeMb": 5, "maxFiles": 1},
    }


def checklist_schema(*items: dict) -> dict:
    return {
        "schemaVersion": 1,
        "kind": "checklist",
        "settings": {"layout": "single"},
        "sections": [{"id": "sidentity1", "title": "Identity", "items": list(items)}],
    }


def form_question(qid: str = "qnotice1", label: str = "Notice period", **extra) -> dict:
    question = {
        "id": qid,
        "type": "short_text",
        "label": label,
        "required": False,
        "pii": "none",
        "validation": {"maxLength": 500},
    }
    question.update(extra)
    return question


def ok(resp, status: int = 200):
    assert resp.status_code == status, f"{resp.status_code}: {resp.content[:400]!r}"
    return resp.json()


# --- requisitions --------------------------------------------------------------------------------


def raise_requisition(api, raiser, company, department, **over) -> str:
    resp = api(raiser).post(
        f"{base(company)}/requisitions", requisition_body(department, **over), format="json"
    )
    return str(ok(resp, 201)["id"])


def submit_requisition(api, user, company, req_id):
    return api(user).post(f"{base(company)}/requisitions/{req_id}/submit", {}, format="json")


def approve_requisition(api, user, company, req_id):
    return api(user).post(f"{base(company)}/requisitions/{req_id}/approve", {}, format="json")


# --- jobs ----------------------------------------------------------------------------------------


def job_url(company, job_id="", tail: str = "") -> str:
    suffix = f"/{job_id}" if job_id else ""
    return f"{base(company)}/jobs{suffix}{tail}"


def create_job(api, recruiter, company, req_id, *, title="Audit Associate", openings=1):
    return api(recruiter).post(
        job_url(company),
        {"requisitionId": str(req_id), "title": title, "openings": openings},
        format="json",
    )


def patch_job(api, user, company, job_id, body: dict):
    return api(user).patch(job_url(company, job_id), body, format="json")


def set_panel(api, user, company, job_id, panel_users, score_max: int = 100):
    body = {
        "panelIds": [str(u.pk) for u in panel_users],
        "scoreMax": score_max,
        "rounds": [{"name": "Technical"}],
    }
    return api(user).put(job_url(company, job_id, "/panel"), body, format="json")


def set_test_set(api, user, company, job_id, *, max_marks: int = 50, pass_marks: int = 20):
    return api(user).put(
        job_url(company, job_id, "/assessment"),
        {"maxMarks": max_marks, "passMarks": pass_marks, "instructions": "Answer all."},
        format="json",
    )


def set_checklist(api, user, company, job_id):
    return api(user).put(
        job_url(company, job_id, "/document-checklist"),
        {"schema": checklist_schema(checklist_item())},
        format="json",
    )


def upload_offer_template(api, user, company, name: str = "Standard"):
    return api(user).post(
        f"{base(company)}/offer-templates",
        {"file": SimpleUploadedFile("offer.docx", docx_bytes(), DOCX_TYPE), "name": name},
        format="multipart",
    )


def check_offer_template(api, user, company, template_id):
    return api(user).post(f"{base(company)}/offer-templates/{template_id}/check", {}, format="json")


def assign_offer_template(api, user, company, job_id, template_id):
    return api(user).put(
        job_url(company, job_id, "/offer-template"), {"templateId": str(template_id)}, format="json"
    )


def add_form_question(api, user, company, job_id, question: dict | None = None):
    """Open the job's draft (creates the default block), then save it with one extra question."""
    client = api(user)
    draft = ok(client.get(job_url(company, job_id, "/form/draft")))
    schema = dict(draft["schema"])
    schema["sections"] = [
        *(sec for sec in schema["sections"] if sec["id"] != "sextra1"),  # re-saving replaces it
        {"id": "sextra1", "title": "More about you", "items": [question or form_question()]},
    ]
    return client.put(job_url(company, job_id, "/form/draft"), {"schema": schema}, format="json")


def publish_form(api, user, company, job_id):
    return api(user).post(job_url(company, job_id, "/form/publish"), {}, format="json")


def job_action(api, user, company, job_id, action: str, body: dict | None = None):
    return api(user).post(job_url(company, job_id, f"/{action}"), body or {}, format="json")


def build_ready_job(
    api, *, company, department, hm, hr, recruiter, panel_users, title="Audit Associate"
) -> dict:
    """Drive a job to a complete draft through the API: requisition raised by the hiring manager,
    submitted and approved by the HR admin; job created by the recruiter with details, salary,
    panel, test set, checklist, offer template and form. Returns the ids. The job is NOT submitted
    for review; callers decide."""
    req_id = raise_requisition(api, hm, company, department)
    ok(submit_requisition(api, hm, company, req_id))
    ok(approve_requisition(api, hr, company, req_id))
    job_id = str(ok(create_job(api, recruiter, company, req_id, title=title), 201)["id"])
    ok(
        patch_job(
            api,
            recruiter,
            company,
            job_id,
            {
                "description": "Join the audit team.",
                "salaryMin": 800000,
                "salaryMax": 1200000,
                "showSalary": True,
                "closingDate": FUTURE,
            },
        )
    )
    ok(set_panel(api, recruiter, company, job_id, panel_users))
    ok(set_test_set(api, hm, company, job_id))  # assessments.manage: HM or HR, not recruiter
    ok(set_checklist(api, hm, company, job_id))  # checklists.manage: HM or HR
    template_id = str(ok(upload_offer_template(api, hr, company), 201)["id"])
    ok(check_offer_template(api, hr, company, template_id))
    ok(assign_offer_template(api, hm, company, job_id, template_id))
    ok(add_form_question(api, recruiter, company, job_id))
    ok(publish_form(api, recruiter, company, job_id), 201)
    return {"req_id": req_id, "job_id": job_id, "template_id": template_id}


def publish_ready_job(api, *, company, hr, recruiter, job_id) -> dict:
    ok(job_action(api, recruiter, company, job_id, "submit-review"))
    ok(job_action(api, hr, company, job_id, "approve"))
    return ok(job_action(api, hr, company, job_id, "publish"))
