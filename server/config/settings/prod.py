"""Production settings (B07: secure flags live only here; dev runs over http://localhost).

Prod refuses to start with a weak or missing configuration (ImproperlyConfigured) rather than run
open: hosts, CORS origins, https public URL, signing and encryption keys, real mail transport.
"""

import base64

from django.core.exceptions import ImproperlyConfigured

from core.env import env_list, env_optional

from .base import *  # noqa: F403

ENVIRONMENT = "prod"
IS_PROD = True
DEBUG = False


def _require_explicit_list(name: str) -> list[str]:
    values = env_list(name)
    if not values:
        raise ImproperlyConfigured(f"{name} must be set in production (comma-separated)")
    if any(v == "*" for v in values):
        raise ImproperlyConfigured(f"{name} must not contain '*' in production")
    return values


ALLOWED_HOSTS = _require_explicit_list("ALLOWED_HOSTS")
CORS_ALLOWED_ORIGINS = _require_explicit_list("CORS_ALLOWED_ORIGINS")
CORS_ALLOW_ALL_ORIGINS = False

if not PUBLIC_URL.startswith("https://"):  # noqa: F405
    raise ImproperlyConfigured("PUBLIC_URL must be an https:// URL in production")

# The app must sit behind nginx: with 0 trusted proxies every client would share nginx's address
# (rate limits, lockouts and the event log's IP would be useless) and a forged X-Forwarded-For
# could never be told from a real one. Port 8000 must not be reachable except from nginx.
if TRUSTED_PROXY_COUNT < 1:  # noqa: F405
    raise ImproperlyConfigured(
        "TRUSTED_PROXY_COUNT must be at least 1 in production (the app runs behind nginx; "
        "port 8000 must not be reachable directly)"
    )

if len(JWT_SIGNING_KEY.encode()) < 32:  # noqa: F405
    raise ImproperlyConfigured("JWT_SIGNING_KEY must be at least 32 bytes in production")
try:
    _hmac = base64.urlsafe_b64decode(HMAC_KEY + "=" * (-len(HMAC_KEY) % 4))  # noqa: F405
except Exception:  # noqa: BLE001
    raise ImproperlyConfigured("HMAC_KEY must be urlsafe base64 in production") from None
if len(_hmac) < 32:
    raise ImproperlyConfigured("HMAC_KEY must decode to at least 32 bytes in production")

for _name in ("JWT_SIGNING_KEY", "HMAC_KEY", "ENCRYPTION_KEYS"):
    if not globals().get(_name):
        raise ImproperlyConfigured(f"{_name} must be set in production")

if MAIL_TRANSPORT != "smtp":  # noqa: F405
    raise ImproperlyConfigured("MAIL_TRANSPORT must be 'smtp' in production")
if env_optional("DEV_MAIL_REDIRECT_TO"):
    raise ImproperlyConfigured("DEV_MAIL_REDIRECT_TO must be empty in production (J03)")
if env_optional("DEV_EXTRA_SENDER_DOMAINS"):
    raise ImproperlyConfigured("DEV_EXTRA_SENDER_DOMAINS must be empty in production (J04)")
if len(SECRET_KEY) < 32:  # noqa: F405
    raise ImproperlyConfigured("DJANGO_SECRET_KEY must be at least 32 characters in production")

# Behind nginx (TLS terminates there): trust its forwarded protocol header only.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = True
SECURE_REDIRECT_EXEMPT = [r"^healthz$", r"^readyz$"]  # container health checks speak plain http
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = False
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
SECURE_REFERRER_POLICY = "same-origin"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
# The refresh cookie (U04) reads this to set Secure; dev over http leaves it False.
AUTH_COOKIE_SECURE = True
