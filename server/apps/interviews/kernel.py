"""Interview kernel functions others rely on (CONTRACTS 5.3)."""

from __future__ import annotations

from apps.interviews.models import InterviewDecision


def latest_decision(application_id, *, round_no: int | None = None) -> InterviewDecision | None:
    """The decision that counts for an application: the newest entry that no later entry
    supersedes ("a changed decision is a new entry with a reason; the latest entry counts").

    With ``round_no`` only that round is considered; without it, the newest across all rounds.
    ``None`` when nobody decided yet.
    """
    qs = InterviewDecision.objects.filter(
        interview__application_id=application_id, superseded_by__isnull=True
    )
    if round_no is not None:
        qs = qs.filter(round_no=round_no)
    return qs.select_related("interview").order_by("-created_at", "-id").first()


def last_round_no(job) -> int:
    """The highest round number configured on the job (AS-31): ``max(rounds[].no)``, 1 if the list
    is empty or malformed."""
    numbers = []
    for item in job.rounds or []:
        try:
            numbers.append(int(item["no"]))
        except (KeyError, TypeError, ValueError):
            continue
    return max(numbers, default=1)
