"""Applications of one company, from the public submit to their final stage.

Candidates apply through the real public submit (form token, resume upload, engine validation,
status email); staff then move each one with the real services as the right person: the recruiter
moves and schedules, the panel records decisions, the hiring manager scores and releases offers,
the HR admin requests and verifies documents and rejects, the candidate uploads, accepts or
declines. Every step first looks at the database and does nothing if it is already done, so a
re-run (or a run after a crash) carries on from where the application is.
"""

from __future__ import annotations

import datetime as dt
import time
from dataclasses import dataclass
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.db import transaction

from apps.applications.kernel import CLOSED_STAGES, lock_application, move_stage
from apps.applications.models import CUSTOM_PREFIX, Application
from apps.applications.services.moves import (
    RejectionEmail,
    move_application,
    reject_application,
)
from apps.assessments.models import AssessmentResult
from apps.assessments.scoring import Entry, record_result
from apps.candidates import access
from apps.candidates.services import apply as apply_service
from apps.candidates.services import uploads
from apps.documents import candidate_service as docs_candidate
from apps.documents import request_service, review_service
from apps.documents.models import DocumentRequest
from apps.forms.selectors import published_version
from apps.interviews.models import Interview, InterviewDecision, NegotiatedSalary
from apps.interviews.services.attendance import set_attendance
from apps.interviews.services.change import set_response
from apps.interviews.services.decision import record_decision
from apps.interviews.services.salary import forward_salary
from apps.interviews.services.schedule import schedule_interview
from apps.jobs.models import JobPost
from apps.offers import candidate_service as offer_candidate
from apps.offers import hiring_record, letters
from apps.offers.models import OfferLetter
from apps.ops.demo import content, marks
from apps.ops.demo.foundation import CompanyBundle, make_upload
from apps.ops.demo.tally import Tally
from core.normalize import email_hash
from core.sequences import ist_today
from core.tenancy import system_context

IST = ZoneInfo("Asia/Kolkata")
PRE_INTERVIEW = ("applied", "screening", "shortlisted")

# target -> the steps that bring a fresh application there, in order
_TO_R2 = ("marks", "pass1", "pass2")
_TO_DOCS = (*_TO_R2, "docs_request", "docs_submit", "docs_verify")
TARGETS: dict[str, tuple[str, ...]] = {
    "applied": (),
    "applied_knockout": (),
    "screening": ("screening",),
    "shortlisted": ("shortlisted",),
    "custom": ("custom",),
    "interview_awaiting": ("marks", "iv1"),
    "interview_confirmed": ("marks", "iv1:confirmed"),
    "interview_declined": ("marks", "iv1:declined"),
    "interview_no_show": ("marks", "iv1:confirmed", "absent1"),
    "interview_round2": ("marks", "pass1", "iv2:confirmed"),
    "documents_sent": (*_TO_R2, "docs_request"),
    "documents_submitted": (*_TO_R2, "docs_request", "docs_submit"),
    "documents_reupload": (*_TO_R2, "docs_request", "docs_submit", "docs_reupload"),
    "documents_cancelled": (*_TO_R2, "docs_request", "docs_cancel"),
    "offer_withdrawn": (*_TO_DOCS, "offer_release", "offer_withdraw"),
    "offer_released": (*_TO_DOCS, "offer_release", "offer_revise"),
    "hired": (
        *_TO_R2,
        "salary",
        "docs_request",
        "docs_submit",
        "docs_verify",
        "offer_release",
        "offer_accept",
        "record",
    ),
    "offer_declined": (*_TO_DOCS, "offer_release", "offer_decline"),
    "rejected_early": ("screening", "reject"),
    "rejected_interview": ("marks", "iv1:confirmed", "fail1", "reject"),
    "withdrawn": ("screening", "withdraw"),
}


@dataclass
class Planned:
    job_key: str
    target: str
    number: int  # demo candidate number


def build_plan(slug: str, size: str) -> list[Planned]:
    base = 0 if slug == "vdtc" else 100
    entries = list(enumerate(content.NORMAL_PLAN))
    if size == "small":
        entries = [(i, e) for i, e in entries if i in content.SMALL_INDEXES]
    plan = [Planned(job, target, base + i + 1) for i, (job, target) in entries]
    if slug == "vite":  # one person applies to both companies (G02)
        plan.append(Planned("a", "screening", 1))
    return plan


class Pipeline:
    def __init__(self, c: CompanyBundle, jobs: dict[str, JobPost], tally: Tally) -> None:
        self.c, self.jobs, self.tally = c, jobs, tally
        self.rec, self.hr = c.ctx("rec"), c.ctx("hr")
        self.hm, self.p1 = c.ctx("hm1"), c.ctx("panel1")
        self.public = system_context(c.company, source="public")

    # ----------------------------------------------------------------------------------------
    # applying

    def apply_all(self, plan: list[Planned]) -> list[tuple[Application, Planned]]:
        """Submit every application that is not there yet. Form tokens must be 8 seconds old (G07),
        so the tokens and resumes are prepared first, then one wait, then every submit."""
        ready, found = [], []
        for item in plan:
            job = self.jobs[item.job_key]
            name, email, phone = content.candidate_identity(item.number)
            digest = email_hash(email)
            app = Application.objects.filter(job_post=job, candidate__email_hash=digest).first()
            if app is not None:
                self.tally.existing(self.c.slug, "applications")
                found.append((app, item))
                continue
            version = published_version(job)
            doc = uploads.store_upload(
                job=job,
                schema=version.schema,
                question_id="qresume",
                uploaded_file=make_upload(
                    f"resume-{item.number:03d}.pdf", content.tiny_pdf(f"Resume - {name}")
                ),
                email_hash=digest,
                request=None,
            )
            answers = content.answers_for(
                item.number,
                name=name,
                email=email,
                phone=phone,
                resume_upload_id=str(doc.pk),
                knockout=item.target == "applied_knockout",
                qualification_ids=content.qualification_option_ids(version.schema),
            )
            ready.append((item, job, digest, access.issue_form_token(job.pk), answers))
        if ready:
            time.sleep(apply_service.MIN_SECONDS_TO_SUBMIT + 0.5)
        for item, job, digest, token, answers in ready:
            apply_service.submit_application(
                job_id=job.pk,
                email_hash=digest,
                form_token=token,
                answers=answers,
                website="",
                whatsapp_opt_in=False,
                ip="127.0.0.1",
            )
            app = Application.objects.select_related("candidate").get(
                job_post=job, candidate__email_hash=digest
            )
            marks.mark_created(app, company=self.c.company, key=f"application:{app.number}")
            candidate = app.candidate
            if not marks.is_demo(candidate):
                marks.mark_created(
                    candidate, company=self.c.company, key=f"candidate:{item.number}"
                )
            self.tally.created(self.c.slug, "applications")
            found.append((app, item))
        return found

    # ----------------------------------------------------------------------------------------
    # driving one application

    def fresh(self, app_id) -> Application:
        return Application.objects.select_related("job_post", "candidate", "company").get(pk=app_id)

    def drive(self, app: Application, target: str) -> None:
        for step in TARGETS[target]:
            name, _, arg = step.partition(":")
            getattr(self, f"step_{name}")(self.fresh(app.pk), arg)

    # --- moves ---

    def step_screening(self, app, _arg):
        if app.stage == "applied":
            move_application(self.rec, app.pk, "screening")

    def step_shortlisted(self, app, _arg):
        if app.stage in ("applied", "screening"):
            move_application(self.rec, app.pk, "shortlisted")

    def step_custom(self, app, _arg):
        if app.stage in PRE_INTERVIEW:
            move_application(self.rec, app.pk, f"{CUSTOM_PREFIX}{self.c.custom_stage.pk}")

    def step_reject(self, app, _arg):
        if app.stage in CLOSED_STAGES:
            return
        reason = self.c.reasons[app.pk.int % len(self.c.reasons)]
        reject_application(
            self.hr,
            app.pk,
            reason_id=reason.pk,
            comment="Reviewed by the panel (demo).",
            email=RejectionEmail(),
        )

    def step_withdraw(self, app, _arg):
        if app.stage in CLOSED_STAGES:
            return
        with transaction.atomic():
            locked = lock_application(app.pk)
            move_stage(
                application=locked,
                to_stage="withdrawn",
                source="candidate.withdraw",
                ctx=self.public,
                reason="Accepted another offer elsewhere (demo).",
            )

    # --- test marks and interviews ---

    def step_marks(self, app, _arg):
        if AssessmentResult.objects.filter(application=app).exists():
            return
        marks_given = Decimal(str(18 + (app.pk.int % 30)))
        record_result(
            self.hm,
            app.pk,
            Entry(attended=True, marks=marks_given, set_label="Set A", remark="Demo score"),
        )

    def _interview(self, app, round_no: int) -> Interview:
        found = (
            Interview.objects.filter(application=app, round_no=round_no)
            .exclude(state="cancelled")
            .first()
        )
        if found is not None:
            return found
        if app.stage in ("applied", "screening"):
            move_application(self.rec, app.pk, "shortlisted")
        day = dt.datetime.now(IST)
        starts = (day + dt.timedelta(days=3 + (app.pk.int % 6) + round_no)).replace(
            hour=10 + (app.pk.int % 5), minute=30, second=0, microsecond=0
        )
        virtual = app.pk.int % 2 == 0
        return schedule_interview(
            self.rec,
            app.pk,
            round_no=round_no,
            starts_at=starts,
            duration_minutes=45,
            mode="virtual" if virtual else "in_person",
            venue="" if virtual else "Conference Room 1",
            meeting_url=f"https://meet.example.com/demo-{app.pk.hex[:8]}" if virtual else "",
            candidate_note="Please carry a photo ID.",
        )

    def step_iv1(self, app, response: str):
        self._iv(app, 1, response)

    def step_iv2(self, app, response: str):
        self._iv(app, 2, response)

    def _iv(self, app, round_no: int, response: str) -> Interview:
        interview = self._interview(app, round_no)
        if response and interview.state == "scheduled" and interview.candidate_response != response:
            set_response(
                self.rec,
                interview.pk,
                response=response,
                reason="Has a clash that day (demo)." if response == "declined" else "",
            )
        return interview

    def step_absent1(self, app, _arg):
        interview = self._interview(app, 1)
        if interview.attendance is None:
            set_attendance(self.rec, interview.pk, attendance="absent")

    def _decide(self, app, round_no: int, decision: str, score: str) -> None:
        interview = self._iv(app, round_no, "confirmed")
        if interview.attendance is None:
            set_attendance(self.rec, interview.pk, attendance="present")
        if InterviewDecision.objects.filter(interview=interview).exists():
            return
        record_decision(
            self.p1,
            interview.pk,
            decision=decision,
            score=Decimal(score),
            panel_present_ids=[self.c.users["panel1"].pk, self.c.users["panel2"].pk],
            note="Clear answers and good fundamentals (demo)."
            if decision == "qualified"
            else "Needs more depth on the core topics (demo).",
        )

    def step_pass1(self, app, _arg):
        self._decide(app, 1, "qualified", "7.0")

    def step_pass2(self, app, _arg):
        self._decide(app, 2, "qualified", "8.0")

    def step_fail1(self, app, _arg):
        self._decide(app, 1, "not_qualified", "3.5")

    def step_salary(self, app, _arg):
        if app.job_post_id != self.jobs["a"].pk:  # one negotiated salary per company
            return
        if NegotiatedSalary.objects.filter(application=app).exists():
            return
        interview = Interview.objects.get(application=app, round_no=2)
        forward_salary(
            self.p1,
            interview.pk,
            amount=650000,
            basis="ctc_per_annum",
            note="Agreed after discussion with the candidate (demo).",
        )

    # --- documents ---

    def _request(self, app) -> DocumentRequest | None:
        return DocumentRequest.objects.filter(application=app).order_by("-created_at").first()

    def step_docs_request(self, app, _arg):
        if self._request(app) is None:
            request_service.create_request(self.hr, app.pk)

    def step_docs_submit(self, app, _arg):
        doc_request = self._request(app)
        if doc_request is None or doc_request.state != "sent":
            return
        questions = {q["id"]: q for s in doc_request.snapshot["sections"] for q in s["items"]}
        for item_id, question in questions.items():
            if question["type"] == "file":
                docs_candidate.upload_file(
                    app,
                    item_id=item_id,
                    upload=make_upload(
                        f"{item_id}.pdf", content.tiny_pdf(f"{question['label']} - demo")
                    ),
                )
            else:
                docs_candidate.save_answer(app, item_id=item_id, value="1996-05-17")
        docs_candidate.submit(app)

    def step_docs_reupload(self, app, _arg):
        doc_request = self._request(app)
        if doc_request is None or doc_request.state != "submitted":
            return
        item = doc_request.submissions.filter(state="uploaded").order_by("item_id").first()
        review_service.send_back_item(
            self.hr, item.pk, reason="The scan is not clear. Please upload a sharper copy."
        )
        review_service.return_request(self.hr, doc_request.pk)

    def step_docs_verify(self, app, _arg):
        doc_request = self._request(app)
        if doc_request is None or doc_request.state != "submitted":
            return
        for item in doc_request.submissions.filter(state="uploaded").order_by("item_id"):
            review_service.verify_item(self.hr, item.pk)

    def step_docs_cancel(self, app, _arg):
        doc_request = self._request(app)
        if doc_request is not None and doc_request.state in ("sent", "submitted", "sent_back"):
            request_service.cancel_request(
                self.hr,
                doc_request.pk,
                reason="Raised too early; the panel will meet again (demo).",
            )

    # --- offers ---

    def _letter_input(self, app, *, later: int = 0) -> dict:
        today = ist_today()
        name, title = self.c.cfg["sign"]
        return {
            "designation": self.c.cfg["designation"],
            "joining_date": today + dt.timedelta(days=45 + later),
            "accept_by": today + dt.timedelta(days=10),
            "signatory_name": name,
            "signatory_title": title,
        }

    def _released(self, app) -> OfferLetter | None:
        return OfferLetter.objects.filter(application=app, state="released").first()

    def step_offer_release(self, app, _arg):
        if OfferLetter.objects.filter(application=app).exists():
            return
        preview, _ = letters.preview_letter(
            ctx=self.hm, application_id=app.pk, raw=self._letter_input(app)
        )
        letters.release_letter(ctx=self.hm, application_id=app.pk, preview_id=preview.pk)

    def step_offer_revise(self, app, _arg):
        letter = self._released(app)
        if letter is None or OfferLetter.objects.filter(application=app).count() > 1:
            return
        preview, _ = letters.preview_letter(
            ctx=self.hm, application_id=app.pk, raw=self._letter_input(app, later=7)
        )
        letters.revise_letter(
            ctx=self.hm,
            letter_id=letter.pk,
            reason="Joining date moved by a week (demo).",
            preview_id=preview.pk,
        )

    def step_offer_withdraw(self, app, _arg):
        letter = self._released(app)
        if letter is not None and app.stage == "offer":
            letters.withdraw_letter(
                ctx=self.hm, letter_id=letter.pk, reason="Terms are being revised (demo)."
            )

    def step_offer_accept(self, app, _arg):
        if self._released(app) is not None:
            offer_candidate.accept(app, accepted=True, full_name=app.candidate.full_name)

    def step_record(self, app, _arg):
        """The hiring record is made after the accept commits; make it here if that task failed."""
        if app.stage == "hired" and hiring_record.record_for(app) is None:
            hiring_record.generate(app.pk)

    def step_offer_decline(self, app, _arg):
        if self._released(app) is not None:
            offer_candidate.decline(app, reason="Accepted another offer (demo).")

    # ----------------------------------------------------------------------------------------

    def run(self, plan: list[Planned]) -> None:
        for app, item in self.apply_all(plan):
            self.drive(app, item.target)
