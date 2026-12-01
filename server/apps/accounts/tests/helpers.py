"""Shared helpers for the accounts tests."""

from core.testing.fixtures import TEST_PASSWORD

LOGIN = "/api/v1/auth/login"
REFRESH = "/api/v1/auth/refresh"
LOGOUT = "/api/v1/auth/logout"
ME = "/api/v1/me"
PASSWORD = TEST_PASSWORD


def login(client, user, password=PASSWORD, **extra):
    return client.post(LOGIN, {"email": user.email, "password": password}, format="json", **extra)


def bearer(client, token: str):
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client
