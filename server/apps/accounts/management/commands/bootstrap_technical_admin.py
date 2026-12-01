"""Create the first technical admin from TECHNICAL_ADMIN_EMAIL / _NAME / _INITIAL_PASSWORD (C08).

Safe to run any number of times. It does nothing when any active technical admin exists, whatever
its email. Otherwise an existing user with that email is left exactly as it is (a
changed password is never overwritten). The new account must change its password at first sign-in.
The password is never printed or logged.
"""

from __future__ import annotations

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction

from apps.accounts.models import User
from apps.accounts.services import passwords
from core.errors import DomainError
from core.events import record_event

EMPLOYEE_PREFIX = "TA-"


def _next_employee_id() -> str:
    taken = set(
        User.objects.filter(employee_id__startswith=EMPLOYEE_PREFIX).values_list(
            "employee_id", flat=True
        )
    )
    number = 1
    while f"{EMPLOYEE_PREFIX}{number:04d}" in taken:
        number += 1
    return f"{EMPLOYEE_PREFIX}{number:04d}"


class Command(BaseCommand):
    help = "Create the technical admin account if it does not exist yet (idempotent)."

    def handle(self, *args, **options):
        email = (settings.TECHNICAL_ADMIN_EMAIL or "").strip().lower()
        name = (settings.TECHNICAL_ADMIN_NAME or "Technical Admin").strip()
        password = settings.TECHNICAL_ADMIN_INITIAL_PASSWORD
        if not email:
            raise CommandError("TECHNICAL_ADMIN_EMAIL is not set.")
        has_admin = User.objects.filter(is_technical_admin=True, status=User.STATUS_ACTIVE).exists()
        if has_admin:  # whatever its email: the system already has someone in charge (L6)
            self.stdout.write(
                "An active technical admin already exists; nothing changed. "
                "Use the Users screen to add or change administrators."
            )
            return
        existing = User.objects.filter(email=email).first()
        if existing is not None:
            note = (
                "" if existing.is_technical_admin else " (it is not a technical admin; left alone)"
            )
            self.stdout.write(f"Technical admin {email} already exists{note}; nothing changed.")
            return
        if not password:
            raise CommandError(
                "TECHNICAL_ADMIN_INITIAL_PASSWORD is not set; the technical admin was not created."
            )
        try:
            passwords.validate_new_password(password, email=email, full_name=name)
        except DomainError as exc:
            raise CommandError(
                f"TECHNICAL_ADMIN_INITIAL_PASSWORD is not allowed. {exc.detail}"
            ) from None
        try:
            with transaction.atomic():
                user = User.objects.create_user(
                    email,
                    password,
                    full_name=name,
                    employee_id=_next_employee_id(),
                    is_technical_admin=True,
                    must_change_password=True,
                )
                record_event(
                    event_type="accounts.user.created",
                    subject=user,
                    source="system",
                    payload={"email": email, "is_technical_admin": True, "via": "bootstrap"},
                )
        except IntegrityError:  # two runs at once: the other one created it
            self.stdout.write(f"Technical admin {email} already exists; nothing changed.")
            return
        self.stdout.write(
            self.style.SUCCESS(f"Created technical admin {email} (employee id {user.employee_id}).")
        )
        self.stdout.write("It must change its password at first sign-in.")
