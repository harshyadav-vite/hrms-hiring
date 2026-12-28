"""Base settings. dev/test/prod do ``from .base import *`` and override (CONTRACTS section 4.1)."""

from pathlib import Path

from core.env import (
    ROOT_DIR,
    env_bool,
    env_int,
    env_list,
    env_optional,
    env_required,
)

BASE_DIR = Path(__file__).resolve().parent.parent.parent  # server/
REPO_ROOT = ROOT_DIR

ENVIRONMENT = env_optional("ENVIRONMENT", "dev")  # dev | test | e2e | prod
IS_PROD = ENVIRONMENT == "prod"

SECRET_KEY = env_required("DJANGO_SECRET_KEY")
DEBUG = env_bool("DEBUG", False)
ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "localhost,127.0.0.1")
PUBLIC_URL = env_optional("PUBLIC_URL", "http://localhost:5173")
APP_VERSION = env_optional("APP_VERSION", "1.7.0")

# The domain apps, in dependency-friendly order (CONTRACTS section 2). Nobody edits this list.
HRMS_APPS = [
    "accounts",
    "companies",
    "masters",
    "notifications",
    "messaging",
    "requisitions",
    "jobs",
    "forms",
    "assessments",
    "candidates",
    "applications",
    "stages",
    "interviews",
    "documents",
    "offers",
    "blacklist",
    "search",
    "printing",
    "ops",
]

# No django.contrib.admin, sessions or messages (C15).
INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.staticfiles",
    "django.contrib.postgres",  # ArrayField
    "rest_framework",
    "corsheaders",
    "django_celery_beat",
    "django_celery_results",
    "core",
    *[f"apps.{name}" for name in HRMS_APPS],
]
# drf_spectacular is added in dev.py only (C16).

# Order is part of the contract (CONTRACTS section 4.21). Later checkpoints insert the CORS, browser
# origin guard and audit middleware at the marked places.
MIDDLEWARE = [
    "core.middleware.RequestIdMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "core.middleware.DynamicCorsMiddleware",
    "core.middleware.BrowserOriginGuardMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "core.middleware.AccessLogMiddleware",
    "core.middleware.AuditSafetyNetMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": ["django.template.context_processors.request"]},
    }
]

APPEND_SLASH = False  # no trailing slashes anywhere (CONTRACTS section 2.1)

AUTH_USER_MODEL = "accounts.User"

DB_NAME = env_required("DB_NAME")
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": DB_NAME,
        "USER": env_optional("DB_USER", "postgres"),
        "PASSWORD": env_required("DB_PASSWORD"),
        "HOST": env_optional("DB_HOST", "localhost"),
        "PORT": env_optional("DB_PORT", "5432"),
        "TEST": {"NAME": f"test_{DB_NAME}"},
    }
}
# Rate-limit counters get their own connection to the same database (core.ratelimit.hit): each hit
# commits at once, so a bucket row is never locked by a request's open transaction and a counted
# attempt survives a rolled-back request. Raw SQL only; no model is routed to it. Tests mirror the
# default database; ``RATELIMIT_DB_ALIAS`` says which connection ``hit`` uses (test.py: "default").
DATABASES["ratelimit"] = {**DATABASES["default"], "TEST": {"MIRROR": "default"}}
RATELIMIT_DB_ALIAS = "ratelimit"
# Settled (U00 follow-up): the project-wide default stays Django's legacy AutoField because
# third-party
# apps (django-celery-beat) ship migrations for it and would otherwise want a new migration. Every
# domain model uses a UUIDv7 primary key (core.base_models.BaseModel); the few bookkeeping tables
# without one (Sequence, IdempotencyRecord, ...) get BigAutoField from their own AppConfig
# (`default_auto_field`), which every apps/<x>/apps.py and core/apps.py sets explicitly.
DEFAULT_AUTO_FIELD = "django.db.models.AutoField"

LANGUAGE_CODE = "en-in"
USE_TZ = True
TIME_ZONE = "Asia/Kolkata"
USE_I18N = False

STATIC_URL = "static/"

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]

# DB cache table (A03). reset-db.ps1 runs createcachetable.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": "hrms_cache",
    }
}

DATA_UPLOAD_MAX_MEMORY_SIZE = FILE_UPLOAD_MAX_MEMORY_SIZE = 12 * 1024 * 1024

# --- DRF -----------------------------------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["djangorestframework_camel_case.render.CamelCaseJSONRenderer"],
    "DEFAULT_PARSER_CLASSES": [
        "djangorestframework_camel_case.parser.CamelCaseJSONParser",
        "djangorestframework_camel_case.parser.CamelCaseMultiPartParser",  # file uploads
    ],
    "DEFAULT_AUTHENTICATION_CLASSES": ["core.auth.JWTAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "EXCEPTION_HANDLER": "core.errors.handler.problem_exception_handler",
    "UNAUTHENTICATED_USER": None,
    "TEST_REQUEST_DEFAULT_FORMAT": "json",
    # `?format=` belongs to the export endpoints (xlsx|csv), not to DRF content negotiation.
    "URL_FORMAT_OVERRIDE": None,
}
JSON_UNDERSCOREIZE = {
    "no_underscore_before_number": True,
    "ignore_fields": (
        "schema",
        "draftSchema",
        "answers",
        "snapshot",
        "brandTokens",
        "payload",
        "context",
        "params",
        "value",
    ),
}
# djangorestframework-camel-case reads only JSON_CAMEL_CASE; without this the fields above were
# underscoreized on input (e.g. brandTokens.headingFont arrived as heading_font).
JSON_CAMEL_CASE = {"JSON_UNDERSCOREIZE": JSON_UNDERSCOREIZE}

# Refresh-cookie Secure flag (U04 reads it); True only in prod.py (B07).
AUTH_COOKIE_SECURE = False

# --- CORS ----------------------------------------------------------------------------------------
# Staff paths allow only PUBLIC_URL; public paths allow the union of the companies' allowed origins
# (core.middleware, C09). CORS_ALLOWED_ORIGINS is an extra static list; prod requires it explicitly.
CORS_ALLOWED_ORIGINS = env_list("CORS_ALLOWED_ORIGINS", PUBLIC_URL)
CORS_ALLOW_CREDENTIALS = True  # DynamicCorsMiddleware grants it on staff paths only
CORS_EXPOSE_HEADERS = ["X-Request-Id", "Idempotent-Replay", "Retry-After", "Content-Disposition"]
CORS_ALLOW_HEADERS = [
    "accept", "authorization", "content-type", "origin", "user-agent",
    "idempotency-key", "x-apply-token", "x-hrms-background", "x-request-id",
]  # fmt: skip
CORS_PREFLIGHT_MAX_AGE = 600

# --- Celery (CONTRACTS section 4.15; U01 completes) ----------------------------------------------
CELERY_BROKER_URL = env_optional("CELERY_BROKER_URL", "redis://127.0.0.1:6379/0")
CELERY_KEY_PREFIX = env_optional("CELERY_KEY_PREFIX", "main")
CELERY_TIMEZONE = "Asia/Kolkata"
CELERY_RESULT_BACKEND = "django-db"
CELERY_BEAT_SCHEDULER = "django_celery_beat.schedulers:DatabaseScheduler"
CELERY_TASK_ACKS_LATE = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_DEFAULT_QUEUE = "default"
CELERY_BROKER_TRANSPORT_OPTIONS = {"global_keyprefix": f"{CELERY_KEY_PREFIX}:"}
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True

# --- Keys and tunables read by later units ---
ENCRYPTION_KEYS = env_list("ENCRYPTION_KEYS")
HMAC_KEY = env_optional("HMAC_KEY")
JWT_SIGNING_KEY = env_optional("JWT_SIGNING_KEY")
ACCESS_TOKEN_MINUTES = env_int("ACCESS_TOKEN_MINUTES", 540)
SESSION_MAX_HOURS = env_int("SESSION_MAX_HOURS", 12)
SESSION_IDLE_MINUTES = env_int("SESSION_IDLE_MINUTES", 30)
# Seconds in which the just-rotated refresh token is accepted once more (same successor); 0 = off.
REFRESH_GRACE_SECONDS = env_int("REFRESH_GRACE_SECONDS", 20)
SESSION_IDLE_WARNING_SECONDS = env_int("SESSION_IDLE_WARNING_SECONDS", 120)
LOGIN_MAX_FAILS = env_int("LOGIN_MAX_FAILS", 5)
LOGIN_WINDOW_MINUTES = env_int("LOGIN_WINDOW_MINUTES", 5)
LOCKOUT_MINUTES = env_int("LOCKOUT_MINUTES", 15)

LOG_LEVEL = env_optional("LOG_LEVEL", "INFO")
LOG_FORMAT = env_optional("LOG_FORMAT", "console")
LOG_FILE_DIR = env_optional("LOG_FILE_DIR")
LOG_RETENTION_DAYS = env_int("LOG_RETENTION_DAYS", 30)

MAIL_TRANSPORT = env_optional("MAIL_TRANSPORT", "file")
MAIL_FILE_DIR = env_optional("MAIL_FILE_DIR")
DEV_MAIL_REDIRECT_TO = env_optional("DEV_MAIL_REDIRECT_TO")
DEV_EXTRA_SENDER_DOMAINS = env_list("DEV_EXTRA_SENDER_DOMAINS")

ALLOW_PRIVATE_MAIL_HOSTS = env_bool("ALLOW_PRIVATE_MAIL_HOSTS", False)

SOFFICE_PATH = env_optional("SOFFICE_PATH")
PG_DUMP_PATH = env_optional("PG_DUMP_PATH")
PG_RESTORE_PATH = env_optional("PG_RESTORE_PATH")
BACKUP_DIR = env_optional("BACKUP_DIR")
BACKUP_RETENTION_DAYS = env_int("BACKUP_RETENTION_DAYS", 30)
BACKUP_ENCRYPTION_PASSPHRASE = env_optional("BACKUP_ENCRYPTION_PASSPHRASE")
CLAMAV_ENABLED = env_bool("CLAMAV_ENABLED", False)
CLAMAV_HOST = env_optional("CLAMAV_HOST")

TECHNICAL_ADMIN_EMAIL = env_optional("TECHNICAL_ADMIN_EMAIL", "tech@vite.co.in")
TECHNICAL_ADMIN_NAME = env_optional("TECHNICAL_ADMIN_NAME", "Technical Admin")
TECHNICAL_ADMIN_INITIAL_PASSWORD = env_optional("TECHNICAL_ADMIN_INITIAL_PASSWORD")
# Refresh and logout use the SameSite=Strict cookie: their Origin must always be the app's own.
# Leave on; the test settings switch it off so API tests need not send an Origin header.
COOKIE_ORIGIN_CHECK = env_bool("COOKIE_ORIGIN_CHECK", True)
BROWSER_ORIGIN_GUARD = env_bool("BROWSER_ORIGIN_GUARD", False)
BROWSER_GUARD_BYPASS_SECRET = env_optional("BROWSER_GUARD_BYPASS_SECRET")
TRUSTED_PROXY_COUNT = env_int("TRUSTED_PROXY_COUNT", 0)
DJANGO_PORT = env_int("DJANGO_PORT", 8000)
VITE_PORT = env_int("VITE_PORT", 5173)

# URL names follow the contract "<app>:<thing>-<action>" (CONTRACTS 2.1), which this check dislikes.
SILENCED_SYSTEM_CHECKS = ["urls.W003"]
