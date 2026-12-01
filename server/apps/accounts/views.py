"""Auth endpoints (CONTRACTS 8.1): login, refresh, logout, /me, password change / forgot / reset.

``login``, ``refresh``, ``logout`` and ``password/change`` return or rotate tokens, so they are
exempt from idempotency keys (their answers must never be stored for 24 h, CONTRACTS 4.9) and are
limited by lockout / throttles instead.
"""

from __future__ import annotations

from django.conf import settings
from django.utils import timezone
from djangorestframework_camel_case.parser import CamelCaseJSONParser
from rest_framework.exceptions import UnsupportedMediaType
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from apps.accounts import selectors
from apps.accounts.serializers import (
    ForgotInputSerializer,
    LoginInputSerializer,
    PasswordChangeInputSerializer,
    ResetInputSerializer,
)
from apps.accounts.services import passwords, sessions
from core.errors import DomainError
from core.ratelimit import throttle
from core.views import BaseAPIView, GlobalAPIView

COOKIE_CODES = frozenset(
    {"TOKEN_REUSED", "REFRESH_INVALID", "SESSION_EXPIRED", "SESSION_IDLE", "SESSION_REVOKED"}
)


def set_refresh_cookie(response, raw: str, session) -> None:
    max_age = max(0, int((session.absolute_expires_at - timezone.now()).total_seconds()))
    response.set_cookie(
        sessions.COOKIE_NAME,
        raw,
        max_age=max_age,
        httponly=True,
        secure=settings.AUTH_COOKIE_SECURE,
        samesite="Strict",
        path=sessions.COOKIE_PATH,
    )


def clear_refresh_cookie(response) -> None:
    response.delete_cookie(
        sessions.COOKIE_NAME,
        path=sessions.COOKIE_PATH,
        samesite="Strict",
    )


class SignedOutView(BaseAPIView):
    """Endpoints reachable without a token. They never read a bearer token."""

    authentication_classes: list = []
    permission_classes = [AllowAny]
    allow_when_password_change_pending = True
    # JSON only (L5): a cross-site HTML form can post urlencoded or multipart data without a
    # preflight, which would make "login CSRF" possible. Anything else is 415.
    parser_classes = [CamelCaseJSONParser]

    def initial(self, request, *args, **kwargs):
        content_type = (request.META.get("CONTENT_TYPE") or "").split(";")[0].strip().lower()
        if request.method == "POST" and content_type and content_type != "application/json":
            raise UnsupportedMediaType(content_type)
        super().initial(request, *args, **kwargs)

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store"
        return response


class LoginView(SignedOutView):
    idempotent = False

    def post(self, request):
        data = LoginInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        payload, session, raw = sessions.login(
            email=data.validated_data["email"],
            password=data.validated_data["password"],
            request=request,
        )
        response = Response(payload)
        set_refresh_cookie(response, raw, session)
        return response


class RefreshView(SignedOutView):
    idempotent = False

    def post(self, request):
        payload, session, raw = sessions.refresh(request.COOKIES.get(sessions.COOKIE_NAME), request)
        response = Response(payload)
        set_refresh_cookie(response, raw, session)
        return response

    def handle_exception(self, exc):
        response = super().handle_exception(exc)
        if isinstance(exc, DomainError) and exc.code in COOKIE_CODES:
            clear_refresh_cookie(response)
        return response


class LogoutView(SignedOutView):
    idempotent = False

    def post(self, request):
        sessions.logout(request.COOKIES.get(sessions.COOKIE_NAME), request)
        response = Response(status=204)
        clear_refresh_cookie(response)
        return response


class MeView(GlobalAPIView):
    allow_when_password_change_pending = True

    def get(self, request):
        return Response(selectors.me_payload(request.user, request.auth))


class PasswordChangeView(GlobalAPIView):
    idempotent = False
    allow_when_password_change_pending = True
    throttle_classes = [throttle("password-change", "10/m")]

    def post(self, request):
        data = PasswordChangeInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        payload = passwords.change_password(
            request.user,
            request.auth.session,
            current=data.validated_data["current_password"],
            new=data.validated_data["new_password"],
            request=request,
        )
        return Response(payload)


class ForgotPasswordView(SignedOutView):
    def post(self, request):
        data = ForgotInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        passwords.request_reset(data.validated_data["email"], request)
        return Response(status=202)


class ResetPasswordView(SignedOutView):
    idempotent = False  # carries the new password: never fingerprint it (AS-116)

    def post(self, request):
        data = ResetInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        passwords.reset_password(
            data.validated_data["token"], data.validated_data["new_password"], request
        )
        return Response(status=204)
