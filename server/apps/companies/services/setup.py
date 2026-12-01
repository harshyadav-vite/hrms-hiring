"""The company set-up checklist (plan "Company set-up comes first", CONTRACTS 12.1).

A company can publish jobs and send mail once three steps are done, each with a passing Test:

1. SMTP + IMAP settings saved and the last Test passed;
2. at least one allowed email domain;
3. an active default sender that passed its Test and is still on an allowed domain.

``Company.setup_complete`` is recomputed (``recompute_setup``) after every change that can affect
a step; ``require_setup_complete`` trusts that stored flag.
"""

from __future__ import annotations

from django.db import transaction

from apps.companies.models import Company, SenderAddress, SmtpConfig
from core.errors import Conflict
from core.events import record_event

STEP_CODES = {"smtp_ok": "SMTP", "domains_ok": "DOMAINS", "sender_ok": "SENDER"}
STEP_HELP = {
    "SMTP": "Save the mail server settings and pass the Test.",
    "DOMAINS": "Add at least one allowed email domain.",
    "SENDER": "Add a sender on an allowed domain, pass its Test and make it the default.",
}


def compute_status(company: Company) -> dict:
    """The three checks, computed from the database right now (no stored flag involved)."""
    from apps.companies.services.senders import sender_domain_allowed

    smtp_ok = SmtpConfig.objects.filter(company=company, last_test_ok=True).exists()
    domains_ok = bool(company.allowed_email_domains)
    default = SenderAddress.objects.filter(
        company=company, status=SenderAddress.STATUS_ACTIVE, is_default=True
    ).first()
    sender_ok = bool(
        default is not None
        and default.last_test_ok is True
        and sender_domain_allowed(company, default.from_email)
    )
    checks = {"smtp_ok": smtp_ok, "domains_ok": domains_ok, "sender_ok": sender_ok}
    return {
        **checks,
        # the v1.1 contract names, kept as aliases
        "smtp": smtp_ok,
        "domains": domains_ok,
        "sender": sender_ok,
        "complete": all(checks.values()),
        "missing": [code for key, code in STEP_CODES.items() if not checks[key]],
    }


def recompute_setup(company: Company, *, request=None) -> bool:
    """Recompute ``setup_complete`` and record an event when it flips. Returns the new value.

    Uses a queryset update so that ``updated_at`` (the settings screen's concurrency token) does
    not move because a Test passed.
    """
    with transaction.atomic():
        locked = Company.objects.select_for_update().get(pk=company.pk)
        complete = compute_status(locked)["complete"]
        if complete != locked.setup_complete:
            Company.objects.filter(pk=locked.pk).update(setup_complete=complete)
            record_event(
                event_type="companies.setup.completed" if complete else "companies.setup.reopened",
                company=locked,
                subject=locked,
                request=request,
                payload={"missing": compute_status(locked)["missing"]},
            )
        company.setup_complete = complete
        return complete


def require_setup_complete(company: Company) -> None:
    """409 ``COMPANY_SETUP_INCOMPLETE`` unless the company finished set-up."""
    complete = (
        Company.objects.filter(pk=company.pk).values_list("setup_complete", flat=True).first()
    )
    if complete:
        return
    missing = compute_status(company)["missing"]
    steps = " ".join(STEP_HELP[code] for code in missing) or "Finish the company set-up."
    raise Conflict(
        f"Company set-up is not finished. {steps}",
        code="COMPANY_SETUP_INCOMPLETE",
        field_errors={"missing": missing} if missing else None,
    )
