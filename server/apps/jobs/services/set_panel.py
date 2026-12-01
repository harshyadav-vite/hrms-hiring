"""Tab 4 (panel, score scale, rounds) and the settings block of tab 6.

Both are "tabs 3-6": they are logged but never send a post back to review."""

from __future__ import annotations

import decimal

from django.db import transaction
from django.db.models import Max

from apps.companies.selectors import list_senders
from apps.interviews.models import Interview, InterviewDecision
from apps.jobs.models import JobPost
from apps.jobs.services.common import lock_job_for_edit
from apps.jobs.services.update_job import active_people
from core.base_models import diff_changed, snapshot
from core.errors import ValidationFailed
from core.events import record_event

MIN_PANEL = 2  # E08 / readiness PANEL_MISSING
MAX_SCORE = decimal.Decimal("1000")
MAX_ROUNDS = 10
MAX_ROUND_NAME = 60


def _fail(field: str, message: str) -> ValidationFailed:
    return ValidationFailed(message, field_errors={field: [message]})


def clean_score_max(value) -> decimal.Decimal:
    try:
        score = decimal.Decimal(str(value))
    except (decimal.InvalidOperation, ValueError):
        raise _fail("score_max", "Enter a number.") from None
    if not score.is_finite() or score <= 0 or score > MAX_SCORE:
        raise _fail("score_max", f"The score scale must be above 0 and at most {MAX_SCORE}.")
    if score != score.quantize(decimal.Decimal("0.1")):
        raise _fail("score_max", "Use at most one decimal place.")
    return score.quantize(decimal.Decimal("0.1"))


def clean_rounds(raw: list[dict]) -> list[dict]:
    """1 to 10 named rounds, numbered from 1 in the order given; names unique."""
    if not 1 <= len(raw) <= MAX_ROUNDS:
        raise _fail("rounds", f"Keep between 1 and {MAX_ROUNDS} rounds.")
    names: list[str] = []
    for item in raw:
        name = " ".join(str(item.get("name", "")).split())
        if not name or len(name) > MAX_ROUND_NAME:
            raise _fail("rounds", f"Give every round a name of up to {MAX_ROUND_NAME} characters.")
        if name.lower() in {n.lower() for n in names}:
            raise _fail("rounds", f'Two rounds are both named "{name}".')
        names.append(name)
    return [{"no": i + 1, "name": name} for i, name in enumerate(names)]


def set_panel(ctx, job_id, *, panel_ids, score_max, rounds, expected_updated_at=None, request=None):
    """Replace the panel (>= 2 active people of this company), the score scale and the rounds.

    A round that already has interviews cannot be removed, and the scale cannot drop below a score
    already given. Returns the job.
    """
    with transaction.atomic():
        job = lock_job_for_edit(ctx, job_id, expected_updated_at=expected_updated_at)
        ids = active_people(ctx, list(panel_ids), "panel_ids")
        if len(ids) < MIN_PANEL:
            raise _fail("panel_ids", "Choose at least two people for the panel.")
        score = clean_score_max(score_max)
        new_rounds = clean_rounds(rounds)

        in_use = (
            Interview.objects.filter(application__job_post=job)
            .exclude(state="cancelled")
            .aggregate(top=Max("round_no"))["top"]
            or 0
        )
        if in_use > len(new_rounds):
            raise _fail(
                "rounds", f"Round {in_use} already has interviews, so it cannot be removed."
            )
        top_score = InterviewDecision.objects.filter(
            interview__application__job_post=job
        ).aggregate(top=Max("score"))["top"]
        if top_score is not None and top_score > score:
            raise _fail("score_max", f"A score of {top_score} has already been given.")

        fields = ["panel", "score_max", "rounds"]
        before = snapshot(job, fields)
        job.score_max = score
        job.rounds = new_rounds
        job.updated_by = ctx.actor
        job.save()
        job.panel.set(ids)
        change = diff_changed(before, snapshot(job, fields))
        if change["after"]:
            record_event(
                event_type="jobs.job.panel_changed",
                actor=ctx.actor,
                company=ctx.company,
                subject=job,
                payload=change,
                request=request,
                source=ctx.source,
            )
    return JobPost.objects.get(pk=job.pk)


def set_settings(ctx, job_id, changes: dict, *, expected_updated_at=None, request=None):
    """Tab 6 settings: default sender, visibility, one application per email, confirmation."""
    with transaction.atomic():
        job = lock_job_for_edit(ctx, job_id, expected_updated_at=expected_updated_at)
        fields = [
            "default_sender_id",
            "visibility",
            "one_application_per_email",
            "confirmation_message",
        ]
        before = snapshot(job, fields)
        if "default_sender_id" in changes:
            sender_id = changes["default_sender_id"]
            if sender_id is not None:
                allowed = {s["id"] for s in list_senders(ctx.company)}
                if str(sender_id) not in allowed:
                    raise _fail(
                        "default_sender_id", "Choose one of the company's sender addresses."
                    )
            job.default_sender_id = sender_id
        if "visibility" in changes:
            job.visibility = changes["visibility"]
        if "one_application_per_email" in changes:
            job.one_application_per_email = bool(changes["one_application_per_email"])
        if "confirmation_message" in changes:
            text = (changes["confirmation_message"] or "").strip()
            if len(text) > 2000:
                raise _fail("confirmation_message", "Keep the message under 2,000 characters.")
            job.confirmation_message = text
        job.updated_by = ctx.actor
        job.save()
        change = diff_changed(before, snapshot(job, fields))
        if change["after"]:
            record_event(
                event_type="jobs.job.settings_changed",
                actor=ctx.actor,
                company=ctx.company,
                subject=job,
                payload=change,
                request=request,
                source=ctx.source,
            )
    return JobPost.objects.get(pk=job.pk)
