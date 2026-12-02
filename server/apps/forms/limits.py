"""Request body cap for the schema-carrying endpoints (U13 review L1).

The body is parsed in ``initial()`` (idempotency fingerprint) before any view code runs, so the cap
has to sit there too: a declared ``Content-Length`` above the limit is refused with 413 before a
byte is read. A body sent without a length is still bounded by Django's
``DATA_UPLOAD_MAX_MEMORY_SIZE`` and by the schema size check after parsing.
"""

from __future__ import annotations

from core.errors import DomainError

MAX_BODY_BYTES = 1_200_000  # a 1 MB schema plus its wrapper


class PayloadTooLarge(DomainError):
    http_status = 413
    code = "PAYLOAD_TOO_LARGE"
    title = "That request is too large"


class BodyCapMixin:
    """Put before ``CompanyAPIView`` in the bases. ``max_body_bytes`` can be raised per view."""

    max_body_bytes = MAX_BODY_BYTES

    def initial(self, request, *args, **kwargs):
        if request.method in ("POST", "PUT", "PATCH"):
            try:
                declared = int(request.META.get("CONTENT_LENGTH") or 0)
            except ValueError:
                declared = 0
            if declared > self.max_body_bytes:
                raise PayloadTooLarge(
                    "That is larger than the form can be. Remove some questions and try again."
                )
        super().initial(request, *args, **kwargs)
