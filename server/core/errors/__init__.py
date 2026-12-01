"""Domain errors (CONTRACTS section 4.3).

Services raise these; ``core.errors.handler.problem_exception_handler`` turns them into
``application/problem+json``. ``detail`` is a plain English sentence a user can act on: the
client shows it in a toast.
"""

from __future__ import annotations


class DomainError(Exception):
    code = "DOMAIN_ERROR"
    http_status = 400
    title = "Request could not be completed"

    def __init__(
        self,
        detail: str = "",
        *,
        code: str | None = None,
        field_errors: dict | None = None,
    ) -> None:
        super().__init__(detail or self.title)
        self.detail = detail or self.title
        if code is not None:
            self.code = code
        self.field_errors = field_errors or None


class ValidationFailed(DomainError):
    http_status = 400
    code = "VALIDATION_ERROR"
    title = "Some details need attention"


class NotFound(DomainError):
    http_status = 404
    code = "NOT_FOUND"
    title = "Not found"


class Forbidden(DomainError):
    http_status = 403
    code = "FORBIDDEN"
    title = "Not allowed"


class Conflict(DomainError):
    http_status = 409
    code = "CONFLICT"
    title = "This conflicts with the current state"


class StaleWrite(Conflict):
    code = "STALE_WRITE"
    title = "This record changed while you were editing"


class StateNotAllowed(Conflict):
    code = "STATE_NOT_ALLOWED"
    title = "This action is not possible in the current state"


class RateLimited(DomainError):
    http_status = 429
    code = "RATE_LIMITED"
    title = "Too many requests"

    def __init__(self, detail: str = "", *, retry_after: int | None = None, **kwargs) -> None:
        super().__init__(detail, **kwargs)
        self.retry_after = retry_after


class Unauthenticated(DomainError):
    http_status = 401
    code = "NOT_AUTHENTICATED"
    title = "Sign in required"


__all__ = [
    "Conflict",
    "DomainError",
    "Forbidden",
    "NotFound",
    "RateLimited",
    "StaleWrite",
    "StateNotAllowed",
    "Unauthenticated",
    "ValidationFailed",
]
