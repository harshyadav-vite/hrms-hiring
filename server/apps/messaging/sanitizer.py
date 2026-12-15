"""Allow-list HTML sanitiser for email templates (security guide section 8, OWASP A03).

The parser and the policies live in ``core.html_sanitizer`` (the job texts use the same code with
their own policy). This module keeps the email entry points under their old names:
``sanitize_html`` defaults to ``EMAIL_POLICY`` (p, br, strong, em, ul, ol, li, a[href], basic
tables), so every messaging caller is unchanged.
"""

from __future__ import annotations

from core.html_sanitizer import (
    ALLOWED_ATTRS,
    ALLOWED_TAGS,
    DROP_WITH_CONTENT,
    EMAIL_POLICY,
    SAFE_SCHEMES,
    VOID_TAGS,
    MarkupTooComplex,
    check_markup,
    sanitize_html,
)

__all__ = [
    "ALLOWED_ATTRS",
    "ALLOWED_TAGS",
    "DROP_WITH_CONTENT",
    "EMAIL_POLICY",
    "SAFE_SCHEMES",
    "VOID_TAGS",
    "MarkupTooComplex",
    "check_markup",
    "sanitize_html",
]
