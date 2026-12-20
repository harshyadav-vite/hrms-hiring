"""``remove_demo``: take the demo data out again, without deleting anything.

The rows to touch are the ones the seeder marked (``marks``) and that were not removed since. Each
goes through the owning app's service, in reverse order of dependency: applications are
withdrawn (closed), job posts closed and archived, requisitions closed or returned, the sender and
custom stage and masters deactivated, users deactivated last. Rows an app has no way to retire
(drafts, an uploaded template, candidates) stay as they are and are counted as left. Non-demo rows
and the event log are never touched.
"""

from __future__ import annotations

from collections import defaultdict

from django.db import transaction

from apps.accounts.models import User
from apps.accounts.services.users import deactivate_user
from apps.applications.kernel import CLOSED_STAGES, lock_application, move_stage
from apps.applications.models import Application
from apps.companies.models import SenderAddress
from apps.companies.services import senders as sender_service
from apps.jobs.models import JobPost
from apps.jobs.services.review_actions import run_action
from apps.masters import services as masters
from apps.masters.kinds import KINDS
from apps.ops.demo import foundation, marks
from apps.ops.demo.guard import assert_dev_only, demo_runtime
from apps.ops.demo.seeder import technical_admin
from apps.requisitions.models import Requisition
from apps.requisitions.services.close_requisition import close_requisition
from apps.requisitions.services.return_requisition import return_requisition
from apps.stages.models import PipelineStage
from apps.stages.services import stages as stage_service
from core.errors import DomainError
from core.events import record_event
from core.tenancy import build_context, system_context

REASON = foundation.DEMO_REASON


class Report:
    def __init__(self) -> None:
        self.removed: dict[str, int] = defaultdict(int)
        self.left: dict[str, int] = defaultdict(int)

    def done(self, what: str) -> None:
        self.removed[what] += 1

    def kept(self, what: str) -> None:
        self.left[what] += 1


def _alive(model, label: str):
    return model.objects.filter(pk__in=marks.alive_ids(label))


def remove() -> Report:
    assert_dev_only()
    tech = technical_admin()
    report = Report()
    with demo_runtime():
        _applications(report)
        _jobs(report, tech)
        _requisitions(report, tech)
        _senders(report, tech)
        _stages(report, tech)
        _masters(report, tech)
        _users(report, tech)
        _left(report)
        record_event(
            event_type=marks.RUN_REMOVED, payload={"removed": dict(report.removed)}, source="system"
        )
    return report


def _ctx(tech: User, company):
    return build_context(tech, company, source="system")


def _applications(report: Report) -> None:
    for app in _alive(Application, "applications.application").select_related("company"):
        if app.stage not in CLOSED_STAGES:
            with transaction.atomic():
                locked = lock_application(app.pk)
                move_stage(
                    application=locked,
                    to_stage="withdrawn",
                    source="candidate.withdraw",
                    ctx=system_context(app.company, source="system"),
                    reason=REASON,
                )
        marks.mark_removed(app, company=app.company, how="closed")
        report.done("applications")


def _jobs(report: Report, tech: User) -> None:
    for job in _alive(JobPost, "jobs.jobpost").select_related("company"):
        ctx = _ctx(tech, job.company)
        try:
            if job.state == "in_review":
                job = run_action(ctx, job.pk, "send_back", comment=REASON)
            if job.state in ("published", "paused"):
                job = run_action(ctx, job.pk, "close", comment=REASON)
            if job.state in ("draft", "closed"):
                run_action(ctx, job.pk, "archive", comment=REASON)
        except DomainError:
            report.kept("job posts")
            continue
        job.refresh_from_db()
        if job.state == "archived":
            marks.mark_removed(job, company=job.company, how="archived")
            report.done("job posts")
        else:
            report.kept("job posts")


def _requisitions(report: Report, tech: User) -> None:
    for req in _alive(Requisition, "requisitions.requisition").select_related("company"):
        ctx = _ctx(tech, req.company)
        try:
            if req.state == "approved":
                close_requisition(ctx, req.pk, comment=REASON)
            elif req.state == "submitted":
                return_requisition(ctx, req.pk, comment=REASON)
            else:  # a draft or returned requisition has no way out in the requisition service
                report.kept("requisitions")
                continue
        except DomainError:
            report.kept("requisitions")
            continue
        marks.mark_removed(req, company=req.company, how="closed")
        report.done("requisitions")


def _senders(report: Report, tech: User) -> None:
    for sender in _alive(SenderAddress, "companies.senderaddress").select_related("company"):
        try:
            if sender.status == "active":
                sender_service.deactivate(
                    ctx=_ctx(tech, sender.company), sender_id=sender.pk, reason=REASON
                )
        except DomainError:
            report.kept("senders")
            continue
        marks.mark_removed(sender, company=sender.company, how="deactivated")
        report.done("senders")


def _stages(report: Report, tech: User) -> None:
    for stage in _alive(PipelineStage, "stages.pipelinestage").select_related("company"):
        try:
            if stage.active:
                stage_service.deactivate_stage(_ctx(tech, stage.company), stage.pk)
        except DomainError:
            report.kept("custom stages")
            continue
        marks.mark_removed(stage, company=stage.company, how="deactivated")
        report.done("custom stages")


def _masters(report: Report, tech: User) -> None:
    for slug in (
        "reasons", "signatories", "skills", "qualifications", "answer-lists",
        "rejection-reasons", "locations", "departments",
    ):  # fmt: skip
        kind = KINDS[slug]
        label = f"{kind.model._meta.app_label}.{kind.model._meta.model_name}"
        for row in _alive(kind.model, label).select_related("company"):
            try:
                if row.status == "active":
                    masters.deactivate(_ctx(tech, row.company), kind, row.pk, REASON)
            except DomainError:
                report.kept(slug)
                continue
            marks.mark_removed(row, company=row.company, how="deactivated")
            report.done(slug)


def _users(report: Report, tech: User) -> None:
    for user in _alive(User, "accounts.user"):
        try:
            if user.is_active:
                deactivate_user(user, reason=REASON, actor=tech, source="system")
        except DomainError:
            report.kept("users")
            continue
        marks.mark_removed(user, company=None, how="deactivated")
        report.done("users")


def _left(report: Report) -> None:
    """Rows with no way to be retired: say how many stay."""
    report.left["candidates"] = len(marks.alive_ids("candidates.candidate"))
    report.left["offer templates"] = len(marks.alive_ids("offers.offertemplate"))
    report.left["form templates"] = len(marks.alive_ids("forms.formtemplate"))
