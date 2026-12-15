from .base import *  # noqa: F403

INSTALLED_APPS = [*INSTALLED_APPS, "core.tests"]  # noqa: F405  (test-only models)

ENVIRONMENT = "test"
IS_PROD = False
DEBUG = False
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True
MAIL_TRANSPORT = "locmem"
# A developer's .env may set these for manual testing; tests must not inherit them. Tests that
# cover the redirect or extra sender domains set them explicitly (settings fixture).
DEV_MAIL_REDIRECT_TO = ""
DEV_EXTRA_SENDER_DOMAINS = []
# Tests run inside one rolled-back transaction per test: counters must roll back with it, or they
# would leak between tests. The tests of the separate connection switch this back on themselves.
RATELIMIT_DB_ALIAS = "default"
LOG_FILE_DIR = ""  # tests never write log files
BROWSER_ORIGIN_GUARD = False
COOKIE_ORIGIN_CHECK = False  # tests that cover the check switch it on
