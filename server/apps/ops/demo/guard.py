"""The dev-only guard and the run environment of a demo run (L03, J03, J04).

Nothing here sends real mail: the run forces a file (or in-memory) mail transport, switches off
the dev-mailbox redirect, runs queued tasks in-process so the files and letters get made, and
stands in for the two network checks of the company mail setup (the SMTP/IMAP Test), which would
otherwise need a real mail server.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from unittest import mock

from django.conf import settings
from django.core.management.base import CommandError
from django.test.utils import override_settings

REFUSAL = "Demo data is dev-only (L03)."


def assert_dev_only() -> None:
    """Refuse in production, however it is detected."""
    environment = str(getattr(settings, "ENVIRONMENT", "") or "").strip().lower()
    if getattr(settings, "IS_PROD", False) or environment == "prod":
        raise CommandError(REFUSAL)


CONVERT_TIMEOUT = 600  # seconds: LibreOffice can take over a minute on a busy machine


def _patient(module):
    """The module's ``docx_to_pdf`` with a long timeout (the normal one is sized for a request)."""
    original = module.docx_to_pdf

    def convert(data, **kwargs):
        return original(data, **{**kwargs, "timeout": CONVERT_TIMEOUT})

    return mock.patch.object(module, "docx_to_pdf", convert)


def _stub_smtp_test(**_kwargs) -> tuple[bool, str]:
    return True, "Demo data: no real mail server is contacted."


def _stub_imap_test(**_kwargs) -> tuple[bool, str]:
    return True, "Demo data: no real mail server is contacted."


@contextlib.contextmanager
def demo_runtime() -> Iterator[None]:
    """Run-time settings for one demo command. Mail goes to the file transport (or stays in memory
    under tests), never to a mailbox; background tasks run in the process."""
    from apps.companies.integrations import imap, smtp
    from apps.offers import hiring_record, letters
    from config.celery import app as celery_app

    transport = "locmem" if settings.MAIL_TRANSPORT == "locmem" else "file"
    previous = (celery_app.conf.task_always_eager, celery_app.conf.task_eager_propagates)
    celery_app.conf.task_always_eager = True
    celery_app.conf.task_eager_propagates = bool(previous[1])
    try:
        with (
            override_settings(MAIL_TRANSPORT=transport, DEV_MAIL_REDIRECT_TO=""),
            mock.patch.object(smtp, "test_smtp", _stub_smtp_test),
            mock.patch.object(imap, "test_imap", _stub_imap_test),
            _patient(letters),
            _patient(hiring_record),
        ):
            yield
    finally:
        celery_app.conf.task_always_eager, celery_app.conf.task_eager_propagates = previous
