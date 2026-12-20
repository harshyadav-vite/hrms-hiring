"""The job posts of a company: details, panel and rounds, form, test set, checklist, offer template,
then review and publishing. Three posts per company: ``a`` published, ``b`` in review, ``c`` closed
once its applications are in. All steps are written to be skipped when already done, so a second
run (or one after a crash) creates nothing twice."""

from __future__ import annotations

import datetime as dt
import html

from apps.assessments import services as assessment_services
from apps.assessments.selectors import current_assessment
from apps.documents import services as document_services
from apps.documents.selectors import job_checklist
from apps.forms import services as form_services
from apps.forms.selectors import published_version
from apps.jobs.models import JobPost
from apps.jobs.services.create_job import create_job
from apps.jobs.services.review_actions import run_action
from apps.jobs.services.set_panel import set_panel
from apps.jobs.services.update_job import update_job
from apps.masters.models import EmploymentType, Qualification
from apps.offers import services as offer_services
from apps.offers.selectors import job_offer_template
from apps.ops.demo import content, marks
from apps.ops.demo.foundation import CompanyBundle, make_upload
from apps.ops.demo.tally import Tally
from core.sequences import ist_today

ROUNDS = ("Technical interview", "HR interview")
SCORE_MAX = 10
MAX_MARKS = 50


def _slug(c: CompanyBundle, title: str) -> str:
    base = "-".join(title.lower().replace("&", " ").split())
    gen = marks.generation()
    return f"demo-{c.slug}-{base}" + (f"-g{gen}" if gen > 1 else "")


def _details(c: CompanyBundle, job: JobPost, key: str, summary: str) -> dict:
    full_time = EmploymentType.objects.filter(company=c.company, name="Full-time").first()
    return {
        "slug": _slug(c, job.title),
        # Rich text (sanitised HTML), as the editor writes it: a paragraph, a heading, lists.
        "description": f"<p>{html.escape(summary, quote=False)}</p>"
        "<h3>About the team</h3>"
        "<p>You will join a <strong>friendly, hands-on</strong> team and learn on real "
        "assignments from day one.</p>",
        "responsibilities": "<ul><li>Work with the team on assignments</li>"
        "<li>Keep clear working papers</li><li>Meet agreed deadlines</li></ul>",
        "requirements": "<ul><li>Strong fundamentals</li><li>Clear communication</li>"
        "<li>A willingness to learn</li></ul>",
        "skills": ["Communication", "Attention to detail", "MS Excel"],
        "location_ids": [loc.pk for loc in c.locations],
        "employment_type_id": full_time.pk if full_time else None,
        "exp_min": {"years": 1, "months": 0},
        "exp_max": {"years": 5, "months": 0},
        "salary_min": 400000,
        "salary_max": 800000,
        "show_salary": True,
        "hiring_manager_id": c.users["hm1"].pk,
        "recruiter_ids": [c.users["rec"].pk],
        "closing_date": ist_today() + dt.timedelta(days=45),
    }


def ensure_job(c: CompanyBundle, key: str, tally: Tally) -> JobPost:
    title, summary = c.cfg["jobs"][key]
    req = c.requisitions["approved"]
    rec, hr = c.ctx("rec"), c.ctx("hr")
    job = JobPost.objects.filter(company=c.company, requisition=req, title=title).first()
    created = job is None
    if created:
        job = create_job(rec, requisition_id=req.pk, title=title, openings=2)
        marks.mark_created(job, company=c.company, key=f"job:{key}")
    (tally.created if created else tally.existing)(c.slug, "job posts")

    if job.state == "draft":
        if not job.description.strip():
            job, _ = update_job(rec, job.pk, _details(c, job, key, summary))
        if job.panel.filter(status="active").count() < 2:
            set_panel(
                rec,
                job.pk,
                panel_ids=[c.users["panel1"].pk, c.users["panel2"].pk],
                score_max=SCORE_MAX,
                rounds=[{"name": name} for name in ROUNDS],
            )
        if published_version(job) is None:
            rows = Qualification.objects.filter(company=c.company, status="active")
            form_services.save_draft(
                rec,
                job,
                content.application_schema(
                    c.company.declaration_text, {r.name: r.pk for r in rows}
                ),
            )
            form_services.publish_form(rec, job)
        if current_assessment(job) is None:
            assessment_services.save_test_set(
                ctx=hr,
                job=job,
                data={
                    "max_marks": MAX_MARKS,
                    "pass_marks": 20,
                    "instructions": "Written test, 60 minutes. Bring a pen and a photo ID.",
                },
            )
            for label in ("Set A", "Set B"):
                assessment_services.add_file(
                    ctx=hr,
                    job=job,
                    upload=make_upload(
                        f"paper-{label[-1].lower()}.pdf", content.tiny_pdf(f"{title} - {label}")
                    ),
                    label=label,
                    kind="paper",
                )
            assessment_services.add_file(
                ctx=hr,
                job=job,
                upload=make_upload("key.pdf", content.tiny_pdf(f"{title} - answer key")),
                label="Answer key",
                kind="answer_key",
            )
        if job_checklist(job) is None:
            document_services.save_checklist(hr, job, content.checklist_schema())
        if job_offer_template(job) is None:
            offer_services.set_job_template(ctx=hr, job=job, template_id=c.template.pk)
        job = run_action(rec, job.pk, "submit_review")
    if job.state == "in_review" and key != "b":
        job = run_action(hr, job.pk, "approve", comment="Approved for publishing (demo).")
    if job.state == "approved" and key != "b":
        job = run_action(hr, job.pk, "publish")
    return JobPost.objects.get(pk=job.pk)


def close_job(c: CompanyBundle, job: JobPost) -> None:
    """Job ``c`` ends closed, after its applications were made while it was published."""
    job.refresh_from_db()
    if job.state == "published":
        run_action(c.ctx("hr"), job.pk, "close", comment="Hiring complete (demo).")
