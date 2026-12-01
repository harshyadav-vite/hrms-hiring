"""New-device sign-in email (C05).

A device is the keyed hash of the browser family, the operating system and the /24 network of the
IP address (/48 for IPv6). A sign-in whose hash this user has never used before sends the user one
email (``staff_new_device``) from the default sender of their default company (AS-22). A mail
problem never blocks the sign-in.
"""

from __future__ import annotations

import ipaddress
import re

import structlog
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import AuthSession, CompanyMembership, User
from apps.companies.models import Company
from core.crypto import keyed_hash
from core.formatting import fmt_datetime
from core.messaging import send_email

log = structlog.get_logger("hrms.accounts")

_BROWSERS = (
    ("edge", re.compile(r"edg(e|a|ios)?/", re.I)),
    ("opera", re.compile(r"opr/|opera", re.I)),
    ("firefox", re.compile(r"firefox|fxios", re.I)),
    ("chrome", re.compile(r"chrome|crios", re.I)),
    ("safari", re.compile(r"safari", re.I)),
)
_SYSTEMS = (
    ("windows", re.compile(r"windows", re.I)),
    ("android", re.compile(r"android", re.I)),
    ("ios", re.compile(r"iphone|ipad|ios", re.I)),
    ("mac", re.compile(r"mac os|macintosh", re.I)),
    ("linux", re.compile(r"linux|x11", re.I)),
)


def user_agent_family(user_agent: str) -> str:
    browser = next((n for n, rx in _BROWSERS if rx.search(user_agent or "")), "other")
    system = next((n for n, rx in _SYSTEMS if rx.search(user_agent or "")), "other")
    return f"{browser}/{system}"


def ip_prefix(ip: str | None) -> str:
    if not ip:
        return "unknown"
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return "unknown"
    width = 24 if address.version == 4 else 48
    return str(ipaddress.ip_network(f"{address}/{width}", strict=False))


def device_hash(user_agent: str, ip: str | None) -> str:
    return keyed_hash(f"{user_agent_family(user_agent)}|{ip_prefix(ip)}", purpose="device")


def is_new_device(user: User, device: str) -> bool:
    return not AuthSession.objects.filter(user=user, device_hash=device).exists()


def mail_company_for(user: User) -> Company | None:
    """The company mail leaves from: the user's default company, else their first active one,
    else (technical admin with no membership) the oldest active company (AS-22)."""
    memberships = CompanyMembership.objects.filter(
        user=user, status="active", company__status="active"
    ).select_related("company")
    chosen = memberships.order_by("-is_default", "created_at").first()
    if chosen is not None:
        return chosen.company
    return Company.objects.filter(status="active").order_by("created_at").first()


def send_staff_email(user: User, email_type: str, context: dict, *, request=None) -> bool:
    """Queue a staff email. Returns False (and logs) instead of raising if it cannot be queued."""
    company = mail_company_for(user)
    if company is None:
        log.warning("accounts.mail_no_company", email_type=email_type)
        return False
    try:
        with transaction.atomic():
            send_email(
                company_id=company.id,
                email_type=email_type,
                to=[user.email],
                context=context,
                recipient_user_id=user.id,
                request=request,
            )
    except Exception:  # noqa: BLE001 - mail must never stop a sign-in or a reset request
        log.error("accounts.mail_failed", email_type=email_type, exc_info=True)
        return False
    return True


def notify_new_device(user: User, session: AuthSession, request) -> None:
    send_staff_email(
        user,
        "staff_new_device",
        {
            "when": fmt_datetime(timezone.now()),
            "ip": session.ip or "unknown",
            "user_agent": (session.user_agent or "unknown")[:200],
        },
        request=request,
    )
