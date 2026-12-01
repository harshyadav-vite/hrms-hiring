"""Status-link tokens (CONTRACTS 5.4). The raw token is shown once; only its keyed hash is stored.

The link is ``PUBLIC_URL/status/<token>``. Opening it also needs the trusted-device cookie or an
OTP (CONTRACTS 6.5): that part is U15 / U20. A token is not an access token (``core.auth`` uses its
own ``typ``), it is only a lookup key into ``Application.status_token_hash``.
"""

from __future__ import annotations

from apps.applications import kernel as application_kernel
from apps.applications.models import Application
from core.crypto import token_hash


def issue_status_token(application: Application) -> str:
    """The raw status token of an application, returned once.

    Right after ``create_application`` this hands out the token created with the application;
    at any other time it issues a **new** token and the old link stops working. Call inside
    ``atomic()``.
    """
    pending = getattr(application, "raw_status_token", None)
    if pending:
        application.raw_status_token = None  # type: ignore[attr-defined]
        return pending
    return application_kernel.rotate_status_token(application)


def application_for_status_token(raw: str) -> Application | None:
    """The application a raw status token belongs to, or ``None``. No timing leak: lookup is by
    keyed hash."""
    if not raw or not isinstance(raw, str) or len(raw) > 200:
        return None
    return (
        Application.objects.select_related("job_post", "candidate", "company")
        .filter(status_token_hash=token_hash(raw))
        .first()
    )
